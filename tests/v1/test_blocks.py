"""The factory's timers and Blocked items. Run: `tests/run-all.sh --noclaude v1_blocks` (tests/test_v1_blocks.sh runs this file)."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib import claude_result
from lib.v1.control import contracts, events, ontology, pipeline
from lib.v1.control.contracts import BLOCK_REASON, LIMIT, REASON, STATE, WORKER
from lib.v1.delivery import runner
from lib.v1.github import pulls
from tests.v1.stubs import TARGET, World, failure
from tests.v1.test_contracts import killed_at_each_write

TIMEOUTS = {"timeouts": pipeline.discover()["timeouts"]}
LINE = {name: pipeline.discover()[name] for name in ("timeouts", "claim", "build", "check")}


class Site(World):
    """A World whose events carry the faked time too, and whose sessions keep running."""

    def __enter__(self):
        super().__enter__()
        self.runner.hold = True
        self._datetime = events.datetime
        events.datetime = SimpleNamespace(now=lambda tz: datetime.now(tz) + self.offset)
        return self

    def __exit__(self, *exc):
        events.datetime = self._datetime
        super().__exit__(*exc)

    def go(self, seconds=0, found=TIMEOUTS):
        self.advance(seconds)
        r = self.tick(found)
        assert r.failed == [], r.failed

    def limit(self, name):
        return self.cfg["limits_seconds"][name]

    def reason(self, item):
        return self.fields(item).get(BLOCK_REASON)

    def session(self, item, role):
        """Start the session the item's state waits for, as its stage does."""
        ctx = self.ctx()
        handle = runner.start_session(ctx, role, "go", runner.session_dir(ctx, self.claim(item)["run_id"], role, 0))
        contracts.update_claim(ctx, item, session=handle)
        return handle


def times_out(state, limit, to, reason=None, windows=1):
    """An item in `state` stays until just before its limit, then goes to `to`, let go of and with its branch kept."""
    with Site() as w:
        item = w.put(state)
        for _ in range(windows):
            w.go(w.limit(limit) - 30)
            assert w.status(item) == state, f"{state} left early"
            w.go(60)
        got, claim, event = w.fields(item), w.claim(item), w.events()[-1]
        assert (got["Status"], got.get(BLOCK_REASON), got.get(WORKER)) == (to, reason, None), got
        assert claim["outcome"] and claim["branch"] and claim["session"] is None
        assert (event["from"], event["to"]) == (state, to) and event["why"].startswith(reason or "it stayed in ") and state in event["why"]
        return w


# ---- one test per row of timeouts.yaml ----


def test_taken_goes_to_ready():
    times_out(STATE.TAKEN, LIMIT.TAKEN, STATE.READY)


def test_building_is_blocked_and_its_session_stopped():
    w = times_out(STATE.BUILDING, LIMIT.BUILDING_BUDGET, STATE.BLOCKED, REASON.KEEPS_FAILING)
    assert len(w.runner.stopped) == 1


def test_checking_is_blocked_after_one_more_try():
    times_out(STATE.CHECKING, LIMIT.CHECKING, STATE.BLOCKED, REASON.KEEPS_FAILING, windows=2)
    with Site() as w:
        item = w.put(STATE.CHECKING)
        first = w.session(item, "checker")
        w.go(w.limit(LIMIT.CHECKING) + 60)
        assert w.runner.stopped == [first["workdir"]] and w.status(item) == STATE.CHECKING
        w.go()
        assert len(w.runner.stopped) == 1  # the new try has its own time


def test_sent_back_is_blocked():
    times_out(STATE.SENT_BACK, LIMIT.RESTART_WINDOW, STATE.BLOCKED, REASON.KEEPS_FAILING)


def test_ci_is_blocked_as_outside_down():
    times_out(STATE.CI, LIMIT.CI, STATE.BLOCKED, REASON.OUTSIDE_DOWN)


def test_merging_is_blocked():
    times_out(STATE.MERGING, LIMIT.MERGING, STATE.BLOCKED, REASON.KEEPS_FAILING)


def test_the_other_timers_belong_to_other_stages():
    ours = {(t["state"], t["limit"]) for t in ontology.default().timeouts if t["limit"] not in TIMEOUTS["timeouts"].OTHERS}
    tested = {("Taken", "taken"), ("Building", "building-budget"), ("Checking", "checking"), ("Sent back", "restart-window")}
    assert ours == tested | {("CI", "ci"), ("Merging", "merging")}
    with Site() as w:
        items = {w.put(s): s for s in (STATE.SHAPING, STATE.PARKED, STATE.READY, STATE.YOUR_MERGE, STATE.INBOX)}
        building = w.put(STATE.BUILDING)
        w.go(w.limit(LIMIT.LEASE) + 60)  # an expired lease alone is delivery/stages/claim.py's
        assert w.status(building) == STATE.BUILDING
        w.go(w.limit(LIMIT.PARKED_ARCHIVE) * 2)
        assert {i: w.status(i) for i in items} == items


def test_the_building_budget_wins_over_the_lease():
    def expire(ctx):
        for card in ctx.board():
            claim = contracts.read_claim(ctx, card.name)[1]
            if card.status == STATE.BUILDING and contracts.when(claim["lease_until"]) < ctx.now():
                contracts.end(ctx, card.name, "lease ran out", STATE.READY, "lease")

    found = {"claim": SimpleNamespace(on_tick=expire), **TIMEOUTS}
    with Site() as w:
        item = w.put(STATE.BUILDING)
        w.go(w.limit(LIMIT.BUILDING_BUDGET) + 60, found)  # both are over
        assert (w.status(item), w.reason(item)) == (STATE.BLOCKED, REASON.KEEPS_FAILING)


# ---- what comes before a timer ----


def test_a_waiting_result_gets_one_tick():
    def finished(w, state):
        if state == STATE.CHECKING:
            w.session(w.item, "checker")
        w.runner.hold = False
        if state == STATE.CI:
            w.checks(w.item, "failure")
            next(iter(w.server.check_runs.values())).append({"name": "optional", "status": "in_progress", "conclusion": None})
        if state == STATE.MERGING:
            pulls.squash_merge(w.core, *contracts.parse_ref(w.claim(w.item)["pr"]))

    for state, limit in ((STATE.BUILDING, LIMIT.BUILDING_BUDGET), (STATE.CHECKING, LIMIT.CHECKING), (STATE.CI, LIMIT.CI),
                         (STATE.MERGING, LIMIT.MERGING)):  # fmt: skip
        with Site() as w:
            w.item = w.put(state)
            finished(w, state)
            w.go(w.limit(limit) + 60)
            assert w.status(w.item) == state and not w.runner.stopped, state
            w.go()  # its stage did not use it
            if state == STATE.CHECKING:
                assert w.runner.stopped  # the second try
                w.go(w.limit(limit) + 60)
            assert w.status(w.item) == STATE.BLOCKED, state
            assert state != STATE.BUILDING or w.events()[-1]["tokens"] == 100  # what the session used is not lost


def test_a_pr_that_cannot_be_read_stops_no_timer():
    for state, limit in ((STATE.CI, LIMIT.CI), (STATE.MERGING, LIMIT.MERGING)):
        with Site() as w:
            item = w.put(state)
            contracts.update_claim(w.ctx(), item, pr=f"{TARGET}#99")
            w.go(w.limit(limit) + 60)
            assert w.status(item) == STATE.BLOCKED, state


def test_a_second_visit_starts_afresh():
    with Site() as w:
        item = w.put(STATE.CHECKING)
        w.go(w.limit(LIMIT.CHECKING) + 60)  # the one more try of this visit is used
        ctx = w.ctx()
        for state in (STATE.SENT_BACK, STATE.BUILDING, STATE.CHECKING):
            w.advance(5)
            ctx.move(item, state, "test")
        w.go(w.limit(LIMIT.CHECKING) + 60)
        assert w.status(item) == STATE.CHECKING
        w.go(w.limit(LIMIT.CHECKING) + 60)
        assert w.status(item) == STATE.BLOCKED


def test_a_session_that_ended_for_an_outside_cause_names_the_reason():
    for error, reason in (("usage-limit", REASON.OUTSIDE_DOWN), ("api-error", REASON.OUTSIDE_DOWN), ("needs-login", REASON.NEEDS_ACCESS),
                          ("bad-result", REASON.KEEPS_FAILING), ("lost", REASON.KEEPS_FAILING)):  # fmt: skip
        with Site() as w:
            w.runner.script("builder", failure(error))
            item = w.put(STATE.BUILDING)
            w.runner.hold = False
            w.go(w.limit(LIMIT.BUILDING_BUDGET) + 60)
            assert (w.status(item), w.reason(item)) == (STATE.BLOCKED, reason), error


def test_time_under_a_usage_limit_does_not_count_where_no_session_can_start():
    with Site() as w:
        waiting, ci = w.put(STATE.SENT_BACK), w.put(STATE.CI)
        reset = w.ctx().now() + timedelta(hours=5)
        w.ctx().event("site.login.claude", contracts.USAGE_LIMIT, contracts.iso(reset))
        w.go(4 * 3600)
        assert w.status(waiting) == STATE.SENT_BACK and w.status(ci) == STATE.BLOCKED
        w.go(3600 + w.limit(LIMIT.RESTART_WINDOW) - 60)
        assert w.status(waiting) == STATE.SENT_BACK
        w.go(120)
        assert (w.status(waiting), w.reason(waiting)) == (STATE.BLOCKED, REASON.KEEPS_FAILING)


def test_time_asleep_does_not_count():
    for state, limit in ((STATE.TAKEN, LIMIT.TAKEN), (STATE.BUILDING, LIMIT.BUILDING_BUDGET), (STATE.SENT_BACK, LIMIT.RESTART_WINDOW),
                         (STATE.CI, LIMIT.CI), (STATE.MERGING, LIMIT.MERGING), (STATE.CHECKING, LIMIT.CHECKING)):  # fmt: skip
        with Site() as w:
            item = w.put(state)
            w.go(w.limit(limit) // 2)
            for hours in (9, 3):  # two gaps in the ticks, each longer than any limit
                w.advance(hours * 3600, asleep=True)
                w.go()
            slept = [e["duration"] for e in w.events() if e["what"] == contracts.ASLEEP]
            assert w.status(item) == state and [round(s, -1) for s in slept] == [9 * 3600, 3 * 3600], (state, slept)
            w.go(w.limit(limit) // 2 - 30)
            assert w.status(item) == state and not w.runner.stopped, state
            w.go(60)
            if state == STATE.CHECKING:
                assert w.runner.stopped == [] and w.status(item) == state  # its one more try, which the next sleep does not use up
                w.advance(9 * 3600, asleep=True)
                w.go(w.limit(limit) - 60)
                assert w.status(item) == state
                w.go(120)
            assert w.status(item) == (STATE.READY if state == STATE.TAKEN else STATE.BLOCKED), state


def test_a_shaping_session_is_not_stopped_for_time_asleep():
    found = {**TIMEOUTS, "shaping": pipeline.discover()["shaping"]}
    with Site() as w:
        item = w.put(STATE.SHAPING)
        w.go(0, found)
        w.advance(9 * 3600, asleep=True)
        w.go(w.limit(LIMIT.SHAPING) - 60, found)
        assert len(w.runner.started) == 1 and w.runner.stopped == []
        w.go(120, found)
        assert len(w.runner.stopped) == 1 and w.status(item) == STATE.SHAPING


def test_sleep_before_a_state_is_not_taken_off_its_time():
    with Site() as w:
        w.go()
        w.advance(9 * 3600, asleep=True)
        w.go()
        w.advance(5)
        item = w.put(STATE.READY)
        contracts.take_claim(w.ctx(), item, "claimed")
        w.ctx().move(item, STATE.TAKEN, "top")
        w.go(w.limit(LIMIT.TAKEN) + 60)
        assert w.status(item) == STATE.READY


def test_a_restart_of_the_mac_counts_as_sleep_until_it_was_on_again():
    with Site() as w:
        item = w.put(STATE.CI)
        pipeline.tick(w.ctx(uptime=lambda: 3600), TIMEOUTS)  # not the real one: a new CI machine is on for less than the 60 s below
        w.advance(9 * 3600)
        r = pipeline.tick(w.ctx(uptime=lambda: 60), TIMEOUTS)  # switched on a minute ago
        assert r.failed == [] and w.status(item) == STATE.CI
        entered = w.ctx().now() - timedelta(minutes=5)  # it cannot have slept longer than it was there
        ctx = w.ctx()
        w.advance(60)
        assert abs(ctx.awake_since(entered) - timedelta(minutes=1)) < timedelta(seconds=5)
        assert round(w.events()[-1]["duration"], -1) == 9 * 3600 - 60


def test_one_bad_item_stops_no_other_timer_and_a_dragged_card_is_left_alone():
    with Site() as w:
        bad, good, dragged = w.put(STATE.CI), w.put(STATE.TAKEN), w.put(STATE.BUILDING)
        del w.server.comments[contracts.read_claim(w.ctx(), bad)[0]]  # no claim: nothing can move it
        w.drag(dragged, STATE.MERGING)
        w.advance(w.limit(LIMIT.BUILDING_BUDGET) * 2)
        failed = w.tick(TIMEOUTS).failed
        assert [what for what, _ in failed] == ["timeouts.on_tick"] and failed[0][1].exceptions[0].__notes__ == [bad]
        assert (w.status(good), w.status(dragged)) == (STATE.READY, STATE.MERGING)


# ---- one test per block reason, and the cap ----


def blocked(w, reason, **how):
    item = w.put(STATE.BUILDING)
    contracts.block(w.ctx(), item, reason, "test", **how)
    return item


def stays(reason):
    with Site() as w:
        item = blocked(w, reason)
        w.go(w.limit(LIMIT.PARKED_ARCHIVE))
        assert (w.status(item), w.reason(item)) == (STATE.BLOCKED, reason) and len(w.events()) == 1


def test_needs_access_waits_for_a_person():
    stays(REASON.NEEDS_ACCESS)


def test_needs_decision_waits_for_a_person():
    stays(REASON.NEEDS_DECISION)


def test_keeps_failing_waits_for_a_person():
    stays(REASON.KEEPS_FAILING)


def test_outside_down_is_cleared_by_code():
    with Site() as w:
        soon = contracts.iso(w.ctx().now() + timedelta(hours=1))
        items = [blocked(w, REASON.OUTSIDE_DOWN), blocked(w, REASON.OUTSIDE_DOWN, error="api-error", retry_at=soon)]
        w.go(w.limit(LIMIT.LEASE) - 30)
        assert [w.status(i) for i in items] == [STATE.BLOCKED, STATE.BLOCKED]
        w.go(60)
        assert [w.status(i) for i in items] == [STATE.READY, STATE.BLOCKED]  # the second knows when to try again
        w.go(3600)
        for i in items:
            assert (w.status(i), w.reason(i), w.claim(i)["counts"]["auto-clears"]) == (STATE.READY, None, 1)
        assert contracts.take_claim(w.ctx(), items[0], "claimed")["counts"]["auto-clears"] == 1


def test_after_n_clears_it_is_keeps_failing():
    with Site(max_auto_clears=2) as w:
        item = w.put(STATE.READY)
        for n in range(1, 4):
            ctx = w.ctx()
            contracts.take_claim(ctx, item, "claimed")
            for state in (STATE.TAKEN, STATE.BUILDING):
                ctx.move(item, state, "test")
            contracts.block(ctx, item, REASON.OUTSIDE_DOWN, "test")
            if n < 3:
                w.go(w.limit(LIMIT.LEASE) + 60)
                assert (w.status(item), w.claim(item)["counts"]["auto-clears"]) == (STATE.READY, n)
        w.go()  # at once: there is nothing to wait for
        event = w.events()[-1]
        assert (w.status(item), w.reason(item)) == (STATE.BLOCKED, REASON.KEEPS_FAILING)
        assert event["to"] == STATE.BLOCKED and event["why"].startswith(REASON.KEEPS_FAILING)  # what the alert reads
        text = contracts.claim_text(item, w.claim(item))
        assert "it keeps failing" in text and "press Retry" in text and "Nothing for now" not in text, text
        n = len(w.events())
        w.go(w.limit(LIMIT.PARKED_ARCHIVE))
        assert w.status(item) == STATE.BLOCKED and len(w.events()) == n


def test_a_clear_counts_once_whenever_it_is_killed():
    def act(ctx, item):
        ctx.write_fields(item, {BLOCK_REASON: REASON.OUTSIDE_DOWN})
        ctx.clock = lambda: contracts.utcnow() + timedelta(hours=1)
        TIMEOUTS["timeouts"].run(ctx, item)

    def check(w, item, n):
        if n == 1:
            return  # killed before it was outside-down
        w.advance(3600)
        r = w.tick(TIMEOUTS)
        assert r.failed == [], r.failed
        got = w.fields(item)
        assert (got["Status"], got.get(BLOCK_REASON), w.claim(item)["counts"]) == (STATE.READY, None, {"auto-clears": 1}), (n, got)

    assert killed_at_each_write(STATE.BLOCKED, act, check) > 4


# ---- the usage limit ----


def limited(now, reset):
    """What the session runner makes of a session at the usage limit, read by lib/claude_result.py."""
    printed = {"type": "result", "subtype": "success", "is_error": True, "result": "You have hit your session limit"}
    if reset:
        printed["resets_at"] = reset.timestamp()
    got = claude_result.parse(json.dumps(printed), "", 1, now.timestamp())
    at = contracts.iso(datetime.fromtimestamp(got.reset, UTC)) if got.reset else None
    return runner.SessionResult(ok=False, error=got.kind, why=got.why, retry_at=at)


def _build(ctx, item):
    """What docs/v1/pipeline.md tells a stage to do with a session's usage limit."""
    got = runner.poll_session(ctx, contracts.read_claim(ctx, item)[1]["session"])
    if got and got.error == contracts.USAGE_LIMIT:
        contracts.block(ctx, item, REASON.OUTSIDE_DOWN, got.why, error=got.error, retry_at=got.retry_at)


def test_a_usage_limit_is_cleared_after_the_reset_and_not_counted():
    found = {"build": SimpleNamespace(handles=[STATE.BUILDING], run=_build), **TIMEOUTS}
    for known in (True, False):  # without a readable reset time: one lease
        with Site(max_auto_clears=0) as w:
            now = w.ctx().now()
            wait = 5 * 3600 if known else w.limit(LIMIT.LEASE)
            w.runner.script("builder", limited(now, now + timedelta(seconds=wait) if known else None))
            item = w.put(STATE.BUILDING)
            w.runner.hold = False
            w.go(0, found)
            assert (w.status(item), w.reason(item), w.claim(item)["error"]) == (STATE.BLOCKED, REASON.OUTSIDE_DOWN, "usage-limit")
            w.go(wait - 60, found)
            assert w.status(item) == STATE.BLOCKED
            w.go(120, found)
            assert (w.status(item), w.reason(item), w.claim(item)["counts"]) == (STATE.READY, None, {})
            assert contracts.take_claim(w.ctx(), item, "claimed")["branch"]  # free to be taken again, on its branch


# ---- Claude is down ----


def line(w, seconds=0):
    """One tick of the real stages of the line."""
    w.go(seconds, LINE)


def asked(w):
    return [d for role, d in w.runner.started if role == "triager"]


def test_a_dead_claude_uses_up_one_ticket_not_the_queue():
    down = "claude-down"
    with Site(outage_retry_seconds=1200) as w:
        w.runner.hold = False
        w.runner.script("builder", failure(down))
        w.runner.script("triager", failure(down), failure("bad-result"), failure(down))
        first, *others = [w.put(STATE.READY) for _ in range(10)]
        untouched = {i: dict(w.gh.items[i]) for i in others}

        def nine_untouched():
            return {i: w.gh.items[i] for i in others} == untouched and not any(w.claim(i) for i in others)

        for _ in range(3):
            line(w)
        assert (w.status(first), w.reason(first), w.claim(first)["error"]) == (STATE.BLOCKED, REASON.OUTSIDE_DOWN, down)
        assert nine_untouched() and asked(w) == [] and not contracts.claude_down(w.ctx()).confirmed
        for n in (1, 2, 3):  # asked at once, then after the config's wait each time
            line(w, 1201 if n > 1 else 0)
            line(w, 1100)
            assert len(asked(w)) == n and w.status(first) == STATE.BLOCKED and nine_untouched(), n
            w.advance(-1100)
        assert len(w.runner.started) == 4  # nothing but the questions was started
        w.cfg["paused"] = True
        line(w, 1201)
        assert len(asked(w)) == 3  # a paused factory asks nothing
        w.cfg["paused"] = False
        w.runner.hold = True
        line(w)  # it answers
        assert len(asked(w)) == 4 and w.status(first) == STATE.BLOCKED
        w.runner.hold = False
        line(w)
        w.runner.hold = True
        assert contracts.claude_down(w.ctx()) is None and w.claim(first)["counts"] == {}  # the ticket did nothing wrong
        for _ in range(2):
            line(w)
        assert w.status(first) == STATE.BUILDING and nine_untouched()  # the ticket that met the outage goes on first
        assert [e["what"] for e in w.events() if e["item"] == contracts.LOGIN] == [down] * 4 + ["claude-answers"]


def test_while_claude_is_down_waiting_work_waits_and_no_timer_runs_out():
    with Site() as w:
        w.runner.hold = False
        w.runner.script("triager", *[failure("claude-down")] * 100)
        w.ctx().event(contracts.LOGIN, contracts.CLAUDE_DOWN, "no answer", frm=TARGET, to="builder:r9-s1")
        checking, sent_back = w.put(STATE.CHECKING), w.put(STATE.SENT_BACK)
        for _ in range(5):
            line(w, 3600)
        assert (w.status(checking), w.status(sent_back)) == (STATE.CHECKING, STATE.SENT_BACK) and w.claim(sent_back)["counts"] == {}
        assert {role for role, _ in w.runner.started} == {"triager"} and len(asked(w)) == 5
        inputs = w.runner.sessions[asked(w)[0]]["inputs"]
        assert (inputs["area"], inputs["repo"], inputs["model_of"]) == (TARGET, None, "builder")  # the login and model that failed
        w.runner.scripts["triager"] = [failure("usage-limit", contracts.iso(w.ctx().now() + timedelta(hours=9)))]
        line(w, 3600)
        assert contracts.claude_down(w.ctx()) is None and contracts.limited_until(w.ctx())  # it answers, with a limit
        assert w.status(checking) == STATE.CHECKING


def test_a_ticket_that_claude_always_fails_on_ends_blocked():
    with Site(max_auto_clears=1) as w:
        w.runner.hold = False
        w.runner.script("builder", *[failure("claude-down")] * 2)
        bad = w.put(STATE.READY)
        for _ in range(12):
            line(w, 300)
        assert (w.status(bad), w.reason(bad), w.claim(bad)["counts"]) == (STATE.BLOCKED, REASON.KEEPS_FAILING, {"auto-clears": 1})
        assert len(asked(w)) == 2 and not contracts.last_outage(w.ctx()).confirmed  # Claude itself was never down


def test_a_claude_that_only_answers_the_question_does_not_use_up_the_queue():
    with Site() as w:
        w.runner.hold = False
        w.runner.script("builder", *[failure("claude-down")] * 500)
        items = [w.put(STATE.READY) for _ in range(10)]
        for _ in range(200):  # 16 hours
            line(w, 300)
        assert w.reason(items[0]) == REASON.KEEPS_FAILING  # it may have been its own fault
        assert w.claim(items[1])["counts"] == {} and w.reason(items[1]) != REASON.KEEPS_FAILING  # then the outage was plain
        assert not any(w.claim(i) for i in items[2:]) and contracts.last_outage(w.ctx()).confirmed
        assert len([e for e in w.events() if e["what"] == contracts.CLAUDE_WORKS]) == 0


def test_a_question_that_cannot_be_asked_is_an_outage_too():
    with Site() as w:
        w.ctx().event(contracts.LOGIN, contracts.CLAUDE_DOWN, "x", to="builder:r1-s")

        def broken(*args):
            raise RuntimeError("no room on the disk")

        w.runner.start = broken
        w.go()
        down = contracts.claude_down(w.ctx())
        assert down.confirmed and "no room on the disk" in down.why


def test_an_outage_found_by_a_session_older_than_the_last_one():
    with Site() as w:
        old = w.session(w.put(STATE.CHECKING), "checker")
        w.runner.hold = False
        for n in (1, 2):
            w.advance(60)
            w.ctx().event(contracts.LOGIN, contracts.CLAUDE_DOWN, "x", to=f"builder:s{n}")
            w.ctx().event(contracts.LOGIN, contracts.CLAUDE_ANSWERS, "y")
            w.ctx().event(contracts.LOGIN, contracts.CLAUDE_WORKS, "z")
        w.runner.sessions[old["workdir"]]["result"] = failure("claude-down")
        runner.poll_session(w.ctx(), old)
        assert contracts.claude_down(w.ctx()).role == "checker"
        w.ctx().event(contracts.LOGIN, contracts.CLAUDE_ANSWERS, "y")
        runner.poll_session(w.ctx(), old)  # the same session, read again
        assert contracts.claude_down(w.ctx()) is None


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                bad = 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(bad)
