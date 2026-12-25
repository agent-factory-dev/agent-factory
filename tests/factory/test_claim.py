"""Claim, lease and heartbeat. Run: `tests/run-all.sh --noclaude v1_claim` (tests/test_v1_claim.sh runs this file)."""

import re
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import contracts, pipeline
from control.contracts import BLOCK_REASON, LIMIT, LOST_RACE, PRIORITY, REASON, STATE, TARGET_REPO, WORKER
from delivery import runner
from github import hierarchy, issues
from tests.factory.fakegh.core import MACHINE_USER
from tests.factory.stubs import GOOD, STAGES, TARGET, WORK, World, failure

CLAIM = {"claim": pipeline.discover()["claim"]}
HOOK = {"claim": SimpleNamespace(on_tick=CLAIM["claim"].on_tick)}  # without the claiming that follows
LOGIN = "factory-bot"


def world(**cfg):
    """A world whose GitHub knows the token's user, so the assignee can be set."""
    w = World(**cfg)
    w.server.route("GET", "/user", lambda *a: (200, {**MACHINE_USER, "login": LOGIN}))
    return w


def tick(w, found=CLAIM, **over):
    r = pipeline.tick(w.ctx(**over), found)
    assert r.failed == [], r.failed
    return r


def assignees(w, item):
    return [a["login"] for a in w.server.issues[w.ctx().issue(item)]["assignees"]]


def claims(w, item):
    return [c for _, c in contracts.notes(w.ctx(), item, "claim")]


def open_claims(w, item):
    return [c for c in claims(w, item) if not c["outcome"]]


def taken(w):
    return [name for name in w.gh.items if w.status(name) == STATE.TAKEN]


def lease_seconds(w):
    return w.cfg["limits_seconds"][LIMIT.LEASE]


# ---- which ticket ----


def test_p0_first_then_the_oldest():
    with world() as w:
        w.put(STATE.READY, **{PRIORITY: None})
        items = [w.put(STATE.READY, **{PRIORITY: p}) for p in ("p2", "p1", "p0", "p1", "p0")]
        order = []
        for _ in items:
            tick(w)
            (item,) = taken(w)  # one worker: one ticket at a time
            tick(w)
            assert taken(w) == [item]
            order.append(items.index(item))
            w.gh.items[item] |= {"Status": STATE.DONE, "Code status": STATE.DONE, WORKER: None}
        assert order == [2, 4, 1, 3, 0], order


def test_what_is_passed_over():
    with world() as w:
        blocker = w.put(STATE.BACKLOG)
        blocked, parent, elsewhere, waiting, last = (w.put(STATE.READY, **{PRIORITY: p}) for p in ("p0", "p0", "p0", "p1", "p3"))
        blocker_issue = w.server.issues[w.ctx().issue(blocker)]
        hierarchy.add_blocked_by(w.core, *w.ctx().issue(blocked), blocker_issue["id"])
        contracts.add_note(w.ctx(), parent, "split", GOOD["split"], "Split")
        w.gh.items[elsewhere][TARGET_REPO] = "lab/not-enabled"
        contracts.take_claim(w.ctx(), waiting, "claimed")
        contracts.end(w.ctx(), waiting, "failed", error="api-error")  # it has a back-off
        tick(w)
        assert taken(w) == [last]
        w.gh.items[last] |= {"Status": STATE.DONE, "Code status": STATE.DONE}
        issues.close(w.core, WORK, blocker_issue["number"], "completed")
        tick(w)
        assert taken(w) == [blocked]


def blocked_on(w, blocker):
    """A new Ready ticket that is blocked by `blocker`."""
    item = w.put(STATE.READY)
    hierarchy.add_blocked_by(w.core, *w.ctx().issue(item), w.server.issues[w.ctx().issue(blocker)]["id"])
    return item


def test_a_ticket_that_needs_one_closed_without_its_work_is_not_claimed():
    with world() as w:
        dropped, merged, by_button = w.put(STATE.DROPPED), w.put(STATE.MERGED), w.put(STATE.DROPPED)
        w.server.issues[w.ctx().issue(by_button)]["state_reason"] = "completed"  # GitHub's default close button
        unsettled = w.put(STATE.BUILDING)
        issues.close(w.core, *w.ctx().issue(unsettled), "completed")  # the card is not Dropped or Done yet
        left = w.put(STATE.DROPPED)
        held = [blocked_on(w, b) for b in (dropped, merged, by_button, unsettled, left)]
        del w.gh.items[left]  # the card was taken off the board
        dragged, rethink, unqueued = w.put(STATE.DROPPED), w.put(STATE.RETHINK), w.put(STATE.READY)
        w.gh.items[unqueued] |= {"Status": STATE.PARKED, "Code status": STATE.PARKED}  # a ticket a person took out of the queue
        for blocker in (rethink, unqueued):
            issues.close(w.core, *w.ctx().issue(blocker), "completed")
        held += [blocked_on(w, b) for b in (dragged, rethink, unqueued)]
        w.drag(dragged, STATE.DONE)  # by a person: not what code wrote
        w.cfg["workers"] = len(held) + 1  # one of them is the Building blocker's
        tick(w)
        assert taken(w) == [] and all(claims(w, item) == [] for item in held), taken(w)


def test_a_ticket_that_needs_one_closed_as_done_is_claimed():
    with world() as w:
        done, by_hand, idea, left = w.put(STATE.DONE), w.put(STATE.DONE), w.put(STATE.PARKED), w.put(STATE.DONE)
        w.server.issues[w.ctx().issue(by_hand)]["state_reason"] = "not_planned"  # merged, then closed by a person
        issues.close(w.core, *w.ctx().issue(idea), "completed")  # never a ticket: the close reason says it
        items = [blocked_on(w, b) for b in (done, by_hand, idea, left)]
        del w.gh.items[left]
        w.cfg["workers"] = len(items)
        tick(w)
        assert taken(w) == items


def test_a_ticket_dropped_with_the_default_close_button_holds_in_the_same_tick():
    found = pipeline.discover()
    with world() as w:
        blocker = w.put(STATE.READY, **{PRIORITY: "p0"})
        item = blocked_on(w, blocker)
        issues.close(w.core, *w.ctx().issue(blocker), "completed")
        tick(w, {name: found[name] for name in ("moves", "claim")})
        assert w.status(blocker) == STATE.DROPPED and w.status(item) == STATE.READY and claims(w, item) == []
        del w.gh.items[blocker]  # then taken off the board: the history still says Dropped
        tick(w)
        assert w.status(item) == STATE.READY and claims(w, item) == []
        w.gh.items[blocker] = {TARGET_REPO: TARGET}  # and put back, with no Status from the factory
        tick(w)
        assert w.status(item) == STATE.READY and claims(w, item) == []


def test_removing_the_link_lets_the_ticket_be_taken():
    with world() as w:
        blocker = w.put(STATE.DROPPED)
        item = blocked_on(w, blocker)
        tick(w)
        assert taken(w) == []
        repo, number = w.ctx().issue(item)
        w.core.rest("DELETE", f"/repos/{repo}/issues/{number}/dependencies/blocked_by/{w.server.issues[w.ctx().issue(blocker)]['id']}")
        tick(w)
        assert taken(w) == [item]


def test_a_closed_ticket_is_not_claimed():
    with world() as w:
        done, item = w.put(STATE.READY, **{PRIORITY: "p0"}), w.put(STATE.READY)
        issues.close(w.core, *w.ctx().issue(done), "completed")
        tick(w)
        assert taken(w) == [item] and claims(w, done) == []


def test_the_worker_count():
    with world(workers=2) as w:
        w.put(STATE.CI)
        w.put(STATE.YOUR_MERGE)  # waits for a person: uses no worker
        ready = [w.put(STATE.READY) for _ in range(3)]
        dragged = w.put(STATE.BUILDING)
        tick(w)
        assert taken(w) == []
        w.drag(dragged, STATE.DONE)  # still being built, whatever the card says
        tick(w)
        assert taken(w) == []
        w.gh.items[dragged]["Code status"] = STATE.DONE
        tick(w)
        assert taken(w) == ready[:1]
        w.cfg["workers"] = 4
        tick(w)
        assert taken(w) == ready


def test_nothing_is_claimed_while_the_login_is_at_its_limit_or_paused():
    with world() as w:
        item = w.put(STATE.READY)
        w.ctx().event("site.login.claude", contracts.USAGE_LIMIT, contracts.iso(w.ctx().now() + timedelta(hours=1)))
        tick(w)
        assert taken(w) == []
        w.advance(3700)
        w.cfg["paused"] = True
        tick(w)
        assert taken(w) == []
        w.cfg["paused"] = False
        tick(w)
        assert taken(w) == [item]


def test_a_ticket_that_cannot_be_read_does_not_stop_the_queue():
    with world() as w:
        gone, item = w.put(STATE.READY, **{PRIORITY: "p0"}), w.put(STATE.READY)
        del w.server.issues[w.ctx().issue(gone)]
        r = pipeline.tick(w.ctx(), CLAIM)
        assert taken(w) == [item] and len(r.failed) == 1 and gone in str(r.failed[0][1]), r.failed


def test_a_ticket_moved_after_the_board_was_read():
    with world() as w:
        item, ctx = w.put(STATE.READY), w.ctx()
        ctx.board()
        w.drag(item, STATE.BACKLOG)
        assert pipeline.dispatch(ctx, CLAIM).failed == [] and claims(w, item) == []


# ---- the claim ----


def test_what_a_claim_leaves():
    with world() as w:
        item = w.put(STATE.READY)
        tick(w)
        (claim,) = claims(w, item)
        assert (claim["worker"], claim["branch"], claim["assignee"]) == ("factory", "factory/1", LOGIN) and claim["run_id"]
        left = (contracts.when(claim["lease_until"]) - w.ctx().now()).total_seconds()
        assert lease_seconds(w) - 60 < left <= lease_seconds(w)
        assert assignees(w, item) == [LOGIN] and w.fields(item)[WORKER] == "factory"
        assert [(e["from"], e["to"]) for e in w.events()] == [(STATE.READY, STATE.TAKEN)]


def test_an_identity_that_cannot_be_assigned():
    with World(identity="app") as w:  # GitHub does not say who the token is (an App)
        item = w.put(STATE.READY)
        tick(w)
        assert taken(w) == [item] and assignees(w, item) == [] and open_claims(w, item)[0]["assignee"] is None
    with world() as w:  # GitHub refuses the login as assignee
        w.server.routes.insert(0, ("POST", re.compile(r".*/assignees$"), lambda *a: (422, {"message": "Validation Failed"})))
        item = w.put(STATE.READY)
        tick(w)
        assert taken(w) == [item] and open_claims(w, item)[0]["assignee"] is None


def test_the_order_of_writes_and_a_kill_before_each():
    """Killed before its 1st, 2nd, ... write. Whatever is left, no Taken ticket is without a claim, now or after the next tick."""
    seen = []
    for n in range(1, 30):
        with world() as w:
            item, writes = w.put(STATE.READY), []
            send, write = w.core._send, w.gh.set_fields

            def note(what, writes=writes, n=n):
                if len(writes) + 1 == n:
                    raise KeyboardInterrupt
                writes.append(what)

            def rest(method, path, *a, send=send, note=note, **k):
                if method != "GET":
                    note(path.rsplit("/", 1)[-1] if method == "POST" else "edit")
                return send(method, path, *a, **k)

            def fields(i, values, write=write, note=note):
                note("/".join(values))
                return write(i, values)

            w.core._send, w.gh.set_fields = rest, fields
            try:
                tick(w)
                finished = True
            except KeyboardInterrupt:
                finished = False
            w.core._send, w.gh.set_fields = send, write
            seen.append(w.status(item))
            assert w.status(item) != STATE.TAKEN or open_claims(w, item), n
            tick(w)
            assert w.status(item) == STATE.TAKEN and len(open_claims(w, item)) == 1, n
            assert w.fields(item)[WORKER] == "factory" and assignees(w, item) == [LOGIN], n
            if finished:
                assert writes == [WORKER, "assignees", "comments", "edit", "Status/Code status/Since"], writes
                break
    assert finished and seen.count(STATE.READY) == 5 and seen[-1] == STATE.TAKEN, seen


def test_a_claim_cut_short_is_taken_off_when_the_ticket_leaves_the_queue():
    with world() as w:
        item = w.put(STATE.READY)
        contracts.take_claim(w.ctx(), item, "claimed", assignee=LOGIN)  # killed before the Status
        w.gh.items[item] |= {"Status": STATE.BACKLOG, "Code status": STATE.BACKLOG}  # and then a human unqueued it
        tick(w)
        assert w.status(item) == STATE.BACKLOG and not open_claims(w, item)
        assert WORKER not in w.fields(item) and assignees(w, item) == []


def test_two_loops_race():
    """The other loop claims at every moment between this one's reads and writes: one wins, the other leaves nothing behind."""
    winners, lost = [], 0
    for n in range(1, 40):
        with world() as w:
            item, calls = w.put(STATE.READY), []
            one, two = w.ctx(worker="one", host="a"), w.ctx(worker="two", host="b")
            send, write = w.core._send, w.gh.set_fields

            def step(calls=calls, n=n, w=w, one=one, send=send, write=write):
                calls.append(1)
                if len(calls) == n:  # loop one runs its whole tick here
                    w.core._send, w.gh.set_fields = send, write
                    assert pipeline.dispatch(one, CLAIM).failed == []

            def rest(*a, send=send, step=step, **k):
                step()
                return send(*a, **k)

            def fields(*a, write=write, step=step):
                step()
                return write(*a)

            two.board(), one.board()  # both saw it in Ready
            w.core._send, w.gh.set_fields = rest, fields
            failed = pipeline.dispatch(two, CLAIM).failed
            interrupted = w.gh.set_fields == write
            w.core._send, w.gh.set_fields = send, write
            (claim,) = open_claims(w, item)
            winners.append(claim["worker"])
            lost += len(claims(w, item)) - 1
            assert w.status(item) == STATE.TAKEN and w.fields(item)[WORKER] == claim["worker"], (n, w.fields(item))
            assert [e["to"] for e in w.events()] == [STATE.TAKEN], (n, w.events())
            assert all(c["outcome"] == LOST_RACE and c["worker"] != claim["worker"] for c in claims(w, item) if c["outcome"]), n
            assert assignees(w, item) == [LOGIN] and failed == [], (n, failed)
            if not interrupted:
                break
    assert not interrupted and {"one", "two"} == set(winners) and lost, winners


def test_the_loser_of_a_race_does_not_take_another_ticket():
    with world() as w:
        first, second = w.put(STATE.READY), w.put(STATE.READY)
        two = w.ctx(worker="two", host="b")
        real = two.write_fields

        def slow(item, fields):  # loop one claims while this loop is between its check and its comment
            two.write_fields = real
            assert pipeline.dispatch(w.ctx(worker="one", host="a"), CLAIM).failed == []
            real(item, fields)

        two.write_fields = slow
        assert pipeline.dispatch(two, CLAIM).failed == []
        assert taken(w) == [first] and w.claim(first)["worker"] == "one" and claims(w, second) == []


def test_a_status_write_that_keeps_failing_makes_one_comment():
    with world() as w:
        first, second = w.put(STATE.READY), w.put(STATE.READY)
        write = w.gh.set_fields

        def refuse(item, fields):
            if fields.get("Status") == STATE.TAKEN:
                raise RuntimeError("no permission")
            return write(item, fields)

        w.gh.set_fields = refuse
        for _ in range(8):
            assert "no permission" in str(pipeline.tick(w.ctx(), CLAIM).failed)
            w.advance(w.cfg["poll_seconds"])
        assert len(claims(w, first)) == 1 and claims(w, second) == []
        w.gh.set_fields = write
        tick(w)
        assert taken(w) == [first] and len(claims(w, first)) == 1


def test_a_claim_cut_short_ends_with_its_lease():
    with world() as w:
        item = w.put(STATE.READY)
        contracts.take_claim(w.ctx(), item, "claimed", assignee=LOGIN)
        w.gh.items[item][TARGET_REPO] = "lab/not-enabled"  # not claimed again
        tick(w)
        assert open_claims(w, item)
        w.advance(lease_seconds(w) + 1)
        tick(w)
        assert w.status(item) == STATE.READY and not open_claims(w, item) and assignees(w, item) == [] and WORKER not in w.fields(item)


# ---- the lease ----


def test_a_block_that_could_not_be_written_is_still_a_block():
    with world() as w:
        item = w.put(STATE.BUILDING)
        ctx, real = w.ctx(), contracts.Ctx.write_fields

        def down(self, item, fields):
            raise RuntimeError("GitHub is down")

        contracts.Ctx.write_fields = down
        try:
            try:
                contracts.block(ctx, item, REASON.NEEDS_ACCESS, "private repo")
                raise AssertionError("did not fail")
            except RuntimeError:
                pass
            assert len(pipeline.tick(w.ctx(), CLAIM).failed) == 1 and w.status(item) == STATE.BUILDING
        finally:
            contracts.Ctx.write_fields = real
        tick(w)
        assert w.status(item) == STATE.BLOCKED and w.fields(item)[contracts.BLOCK_REASON] == REASON.NEEDS_ACCESS


def test_the_heartbeat_edits_the_comment():
    with world() as w:
        w.runner.hold = True
        item = w.put(STATE.BUILDING)
        first, n = w.claim(item), len(w.server.comments)
        w.advance(w.cfg["heartbeat_seconds"] - 60)
        tick(w)
        assert w.claim(item) == first  # not due yet
        for _ in range(10):  # far past the first lease
            w.advance(w.cfg["heartbeat_seconds"])
            tick(w)
        now = w.claim(item)
        assert w.status(item) == STATE.BUILDING and now["lease_until"] > first["lease_until"] and now["run_id"] == first["run_id"]
        assert contracts.when(now["lease_until"]) > w.ctx().now() and len(w.server.comments) == n


def test_the_heartbeat_goes_on_while_paused_and_for_a_dragged_card():
    with world(paused=True) as w:
        w.runner.hold = True
        item = w.put(STATE.BUILDING)
        w.drag(item, STATE.DONE)
        for _ in range(4):
            w.advance(w.cfg["heartbeat_seconds"])
            tick(w)
        assert contracts.when(w.claim(item)["lease_until"]) > w.ctx().now()
        w.runner.lose(w.claim(item)["session"])
        w.drag(item, STATE.BUILDING)
        w.advance(lease_seconds(w) + 1)
        tick(w)
        assert w.status(item) == STATE.BUILDING  # nothing is sent back while paused
        w.cfg["paused"] = False
        tick(w)
        assert w.status(item) == STATE.TAKEN


def test_a_dragged_card_waits_for_moves_before_it_is_sent_back():
    with world() as w:
        item = w.put(STATE.BUILDING)
        w.runner.lose(w.claim(item)["session"])
        w.drag(item, STATE.DONE)
        w.advance(lease_seconds(w) + 1)
        tick(w)
        assert w.status(item) == STATE.DONE and open_claims(w, item) and w.events() == []


def test_one_bad_card_does_not_stop_the_other_heartbeats():
    with world() as w:
        w.runner.hold = True
        bad, good = w.put(STATE.BUILDING), w.put(STATE.BUILDING)
        before = w.claim(good)["lease_until"]
        del w.server.issues[w.ctx().issue(bad)]
        w.advance(w.cfg["heartbeat_seconds"])
        failed = pipeline.Report()
        failed.attempt("tend", CLAIM["claim"].on_tick, w.ctx())
        assert bad in str(failed.failed[0][1]) and w.claim(good)["lease_until"] > before


def test_an_expired_lease_goes_back_to_ready():
    with world() as w:
        w.runner.hold = True
        item = w.put(STATE.BUILDING)
        contracts.update_claim(w.ctx(), item, assignee=LOGIN)
        issues.assign(w.core, *w.ctx().issue(item), [LOGIN])
        old = w.claim(item)
        w.runner.lose(old["session"])
        tick(w, HOOK)
        assert w.status(item) == STATE.BUILDING  # the lease still runs
        w.advance(lease_seconds(w) + 1)
        tick(w, HOOK)
        ended = w.claim(item)
        assert w.status(item) == STATE.READY and ended["outcome"] and ended["branch"] == old["branch"]
        assert WORKER not in w.fields(item) and assignees(w, item) == []
        event = w.events()[-1]
        assert (event["from"], event["to"]) == (STATE.BUILDING, STATE.READY) and "lease" in event["why"] and old["branch"] in event["why"]
        text = [c["body"] for c in w.server.comments.values()][-1]
        assert "tries again when its turn comes" in text and "Branch" not in text  # what a person reads
        tick(w)
        new = w.claim(item)
        assert w.status(item) == STATE.TAKEN and new["branch"] == old["branch"] and new["run_id"] != old["run_id"]


def test_a_ticket_whose_session_keeps_dying_is_blocked():
    def die(w, item):
        """Its session ends without a result, and the lease runs out."""
        if w.status(item) != STATE.TAKEN:
            tick(w)
        ctx, claim = w.ctx(), w.claim(item)
        handle = runner.start_session(ctx, "builder", "go", runner.session_dir(ctx, claim["run_id"], "builder", 0))
        contracts.update_claim(ctx, item, session=handle)
        ctx.move(item, STATE.BUILDING, "started")
        w.runner.lose(handle)
        w.advance(lease_seconds(w) + 1)
        tick(w, HOOK)

    with world(max_retakes=2) as w:
        item, other = w.put(STATE.READY), w.put(STATE.READY)
        for n in (1, 2):
            die(w, item)
            assert w.status(item) == STATE.READY, n
            tick(w)
            contracts.end(w.ctx(), item, "taken limit", STATE.READY, "slow")  # no session died: it counts for nothing
        die(w, item)
        assert (w.status(item), w.fields(item)[BLOCK_REASON]) == (STATE.BLOCKED, REASON.KEEPS_FAILING)
        assert "3 times in a row" in w.events()[-1]["why"] and w.claim(item)["branch"] and claims(w, other) == []
        w.drag(item, STATE.READY)  # a person unblocks it: all its tries again
        w.gh.items[item] |= {"Code status": STATE.READY, BLOCK_REASON: None}
        die(w, item)
        assert w.status(item) == STATE.READY
    with world(max_retakes=None, max_auto_clears=0) as w:
        item = w.put(STATE.READY)
        die(w, item)
        assert w.status(item) == STATE.BLOCKED


def test_an_expired_lease_of_a_taken_ticket_and_of_another_machine():
    with world() as w:
        item = w.put(STATE.READY)
        tick(w, host="old-mac")
        w.advance(lease_seconds(w) - 60)
        tick(w)
        assert w.status(item) == STATE.TAKEN and w.claim(item)["host"] == "old-mac"  # theirs while it lasts
        w.advance(61)
        tick(w)
        assert w.status(item) == STATE.TAKEN and w.claim(item)["host"] == "mac"
        assert [e["to"] for e in w.events()] == [STATE.TAKEN, STATE.READY, STATE.TAKEN]


def test_a_later_state_of_another_machine_changes_hands():
    with world() as w:
        for state in (STATE.CHECKING, STATE.CI, STATE.SENT_BACK, STATE.MERGING, STATE.YOUR_MERGE):
            item = w.put(state)
            contracts.update_claim(w.ctx(), item, host="old-mac")
            old = w.claim(item)
            tick(w)
            assert w.claim(item) == old
            w.advance(lease_seconds(w) + 1)
            tick(w)
            new = w.claim(item)
            assert (w.status(item), new["host"], new["pr"], new["branch"]) == (state, "mac", old["pr"], old["branch"]), state
            assert new["run_id"] != old["run_id"] and len(open_claims(w, item)) == 1


def test_a_takeover_cut_short_is_finished():
    with world() as w:
        item = w.put(STATE.CHECKING)
        contracts.update_claim(w.ctx(), item, host="old-mac")
        old = w.claim(item)
        w.advance(lease_seconds(w) + 1)
        real, left = contracts.save_claim, [2]

        def dies(*a):  # after the old claim is closed, before the new one is written
            left[0] -= 1
            if left[0] == 0:
                raise KeyboardInterrupt
            return real(*a)

        contracts.save_claim = dies
        try:
            tick(w)
            raise AssertionError("not killed")
        except KeyboardInterrupt:
            pass
        finally:
            contracts.save_claim = real
        assert not open_claims(w, item)
        tick(w)
        new = w.claim(item)
        assert w.status(item) == STATE.CHECKING and not new["outcome"] and (new["host"], new["pr"]) == ("mac", old["pr"])
        assert w.fields(item)[WORKER] == "factory"


def test_a_taken_ticket_without_a_claim_goes_back():
    with world() as w:
        item = w.put(STATE.TAKEN)
        w.server.comments.clear()  # someone deleted the comment
        tick(w)
        assert w.status(item) == STATE.TAKEN and len(open_claims(w, item)) == 1
        assert [e["to"] for e in w.events()] == [STATE.READY, STATE.TAKEN]


def test_a_shaping_claim_is_left_to_shaping():
    with world() as w:
        item = w.put(STATE.SHAPING)
        contracts.take_claim(w.ctx(host="old-mac"), item, "shaping")
        w.advance(lease_seconds(w) + 1)
        tick(w)
        assert w.status(item) == STATE.SHAPING and w.claim(item)["host"] == "old-mac"


def test_walk_with_the_other_stages():
    with world() as w:
        w.runner.script("builder", failure("lost"))
        item, found = w.put(STATE.READY), {**STAGES, **CLAIM}
        for _ in range(3):
            tick(w, found)
        assert w.status(item) == STATE.BUILDING
        w.advance(lease_seconds(w) + 1)
        for _ in range(5):
            tick(w, found)
        w.checks(item, "success")
        for _ in range(3):
            tick(w, found)
        assert w.status(item) == STATE.DONE and assignees(w, item) == [] and w.fields(item)[TARGET_REPO] == TARGET
        path = [e["to"] for e in w.events()]
        assert path[:5] == [STATE.TAKEN, STATE.BUILDING, STATE.READY, STATE.TAKEN, STATE.BUILDING], path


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
