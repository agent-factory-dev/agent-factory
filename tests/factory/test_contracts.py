"""The contracts between the stages. Run: `tests/run-all.sh --noclaude contracts` (tests/test_contracts.sh runs this file)."""

import ast
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import FOLDERS, board_fields, contracts, events, ontology, pipeline, status
from control.contracts import (  # fmt: skip
    BLOCK_REASON,
    CONFIDENCE,
    IMPACT,
    LIMIT,
    PRIORITY,
    REASON,
    ROUNDS,
    SIZE,
    SOURCE,
    SOURCE_FIELD,
    STATE,
    VALUE,
    WORKER,
    ContractError,
)
from delivery import runner
from ideas import filing
from tests.factory import words
from tests.factory.fakegh.core import APP_BOT, APP_ID, MACHINE_USER
from tests.factory.stubs import BAD, GOOD, STAGES, TARGET, World, failed_check, failure

DOC = ROOT / "docs" / "pipeline.md"


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"{getattr(fn, '__name__', fn)} did not raise {exc.__name__}")


def ticks(w, n, found=STAGES):
    for _ in range(n):
        r = w.tick(found)
        assert r.failed == [], r.failed


# ---- stage call and hooks ----


def test_run_and_hooks_get_a_ctx():
    seen = []
    note = lambda name: lambda ctx, *a: seen.append((name, type(ctx).__name__, *a))
    found = {"x": SimpleNamespace(handles=[STATE.READY], run=note("run"), on_start=note("start"), on_tick=note("tick"))}
    with World() as w:
        item = w.put(STATE.READY)
        assert pipeline.start(w.ctx(), found).failed == []
        ticks(w, 1, found)
        assert seen == [("start", "Ctx"), ("tick", "Ctx"), ("run", "Ctx", item)], seen
        ctx = w.ctx()
        assert ctx.cfg["workers"] == 1 and ctx.core and ctx.gh is w.gh and ctx.onto.states and ctx.now().tzinfo
        ctx.event(item, "looked", "a test")
        assert w.events()[-1]["what"] == "looked"


def test_discover_takes_modules_that_own_no_state():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "hook.py").write_text("def on_tick(ctx):\n    pass\n")
        assert list(pipeline.discover(d)) == ["hook"]
        for bad in ("handles = []\n", "handles = ['Ready']\ndef on_tick(ctx):\n    pass\n"):  # does nothing; no run for its state
            (Path(d) / "bad.py").write_text(bad)
            raises(ontology.OntologyError, pipeline.discover, d)


def test_hook_order_and_a_failure_stops_nobody():
    seen = []

    def hook(name, fails=False):
        def on_tick(ctx):
            seen.append(name)
            if fails:
                raise RuntimeError("no")

        return SimpleNamespace(on_tick=on_tick)

    names = ["weekly", "claim", "alerts", "timeouts", "shaping", "moves", "readiness"]
    with World() as w:
        w.put(STATE.READY)
        ran = []
        found = {n: hook(n, fails=n == "moves") for n in names} | {
            "x": SimpleNamespace(handles=[STATE.READY], run=lambda c, i: ran.append(i))
        }
        r = w.tick(found)
        assert seen == ["readiness", "moves", "timeouts", "claim", "shaping", "alerts", "weekly"], seen
        assert [what for what, _ in r.failed] == ["moves.on_tick"] and len(ran) == 1


def test_paused_runs_only_the_hooks_that_ask_for_it():
    seen = []
    found = {
        "claim": SimpleNamespace(
            when_paused=True, on_tick=lambda c: seen.append("beat"), handles=[STATE.READY], run=lambda c, i: seen.append(i)
        ),
        "timeouts": SimpleNamespace(on_tick=lambda c: seen.append("timer")),
    }
    with World(paused=True) as w:
        w.put(STATE.READY)
        ticks(w, 1, found)
        assert seen == ["beat"], seen


def test_a_card_a_human_moved_reaches_no_stage():
    with World() as w:
        item = w.put(STATE.BUILDING)
        w.drag(item, STATE.MERGING)
        ticks(w, 1)
        assert w.status(item) == STATE.MERGING and w.server.merged == []


def test_a_board_that_cannot_be_read_is_reported():
    with World() as w:
        r = pipeline.tick(w.ctx(read_board=lambda: 1 / 0), STAGES)
        assert [what for what, _ in r.failed] == [pipeline.BOARD]


def test_event_hook_gets_each_new_event_once():
    got, down = [], [False]

    def on_event(ctx, e):
        if down[0]:
            raise RuntimeError("Discord down")
        got.append((e["item"], e["to"], e["why"].split(":")[0]))

    found = {"alerts": SimpleNamespace(on_event=on_event)}
    with World() as w:
        old, a, b = (w.put(STATE.BUILDING) for _ in range(3))
        contracts.block(w.ctx(), old, REASON.NEEDS_ACCESS, "before the module existed")
        pipeline.start(w.ctx(), found)
        contracts.block(w.ctx(), a, REASON.NEEDS_ACCESS, "the repo is private")
        down[0] = True
        assert len(w.tick(found).failed) == 1 and got == []
        contracts.block(w.ctx(), b, REASON.KEEPS_FAILING, "x")
        with events.path().open("a") as f:
            f.write("not json\n" + '{"half": ')  # a spoiled line is skipped, one being written waits
        down[0] = False
        ticks(w, 2, found)
        assert got == [(a, "Blocked", "needs-access"), (b, "Blocked", "keeps-failing")], got


# ---- sessions ----


def test_a_running_session_stops_no_hook():
    seen = []

    def beat(ctx):
        for card in ctx.board():
            if runner.beating(ctx, contracts.read_claim(ctx, card.name)[1]):
                contracts.update_claim(ctx, card.name, lease_until=contracts.lease_end(ctx))
                seen.append("heartbeat")

    def timers(ctx):
        for card in ctx.board():
            (row, seconds), *_ = contracts.timers(ctx, card.status)
            seen.append("timeout")
            if (ctx.now() - ctx.entered(card.name, card.status)).total_seconds() > seconds:
                runner.stop_session(ctx, contracts.read_claim(ctx, card.name)[1]["session"])
                contracts.block(ctx, card.name, row["reason"], row["limit"])

    def moves(ctx):
        seen.extend("human move" for card in ctx.board() if card.human_moved)

    found = STAGES | {
        "moves": SimpleNamespace(on_tick=moves),
        "timeouts": SimpleNamespace(on_tick=timers),
        "claim": SimpleNamespace(on_tick=beat, **vars(STAGES["claim"])),
    }
    with World() as w:
        w.runner.hold = True
        item = w.put(STATE.TAKEN)
        ticks(w, 1)
        assert w.status(item) == STATE.BUILDING
        lease = w.claim(item)["lease_until"]
        w.advance(300)
        w.drag(item, STATE.DONE)
        w.tick({"moves": found["moves"]})
        w.drag(item, STATE.BUILDING)
        ticks(w, 1, found)
        assert seen == ["human move", "timeout", "heartbeat"], seen
        assert w.claim(item)["lease_until"] > lease and w.status(item) == STATE.BUILDING
        # the 4 h budget and the lease are both over: the budget wins, because timeouts runs before claim
        w.advance(w.cfg["limits_seconds"][LIMIT.BUILDING_BUDGET])
        ticks(w, 1, found)
        assert w.status(item) == STATE.BLOCKED and w.fields(item)[BLOCK_REASON] == REASON.KEEPS_FAILING and w.runner.stopped


def test_timers_put_the_budget_before_the_lease():
    with World() as w:
        assert [t["limit"] for t, _ in contracts.timers(w.ctx(), STATE.BUILDING)] == [LIMIT.BUILDING_BUDGET, LIMIT.LEASE]


def test_a_restarted_loop_finds_or_abandons_a_session():
    with World() as w:
        w.runner.hold = True
        item = w.put(STATE.BUILDING)
        ctx, claim = w.ctx(), w.claim(item)  # all a new process has: the claim comment
        assert runner.poll_session(ctx, claim["session"]) is None and runner.beating(ctx, claim)
        # killed between start and update_claim: starting again in the same workdir is the same session
        again = runner.start_session(ctx, "builder", "build it", claim["session"]["workdir"])
        assert again == claim["session"] and len(w.runner.started) == 1
        assert runner.session_of(claim, claim["session"]["workdir"]) == again and runner.session_of(claim, "/another/round") is None
        # another machine's session: unknown here, no heartbeat from here, and not ours to stop
        there = w.ctx(host="other")
        runner.stop_session(there, claim["session"])
        assert runner.poll_session(there, claim["session"]) is None and not runner.beating(there, claim) and not w.runner.stopped
        # the process was killed: lost, so the lease is left to run out
        w.runner.lose(claim["session"])
        assert runner.poll_session(ctx, claim["session"]).error == "lost" and not runner.beating(ctx, claim)


def test_session_results_are_checked():
    with World() as w:
        ctx = w.ctx()

        def run(role, n):
            return runner.poll_session(ctx, runner.start_session(ctx, role, "go", runner.session_dir(ctx, "r1", role, n)))

        for role in runner.RESULT_SHAPE:
            assert run(role, 0).ok, role
        w.runner.script("checker", runner.SessionResult(ok=True, result={"verdict": "maybe"}, usage={"tokens": 5}))
        w.runner.script("checker", failure("usage-limit", GOOD["claim"]["lease_until"]), failure("bored"))
        bad, limit = run("checker", 1), run("checker", 2)
        assert (bad.ok, bad.error, bad.usage["tokens"]) == (False, "bad-result", 5) and "verdict" in bad.why
        assert limit.error == "usage-limit" and limit.retry_at
        raises(ontology.UnknownName, run, "checker", 3)
        raises(ontology.UnknownName, run, "poet", 0)


# ---- data ----


def test_every_shape_takes_its_good_sample_and_refuses_the_bad():
    assert set(GOOD) == set(BAD) == set(contracts.SHAPES)
    for kind, good in GOOD.items():
        clean = contracts.validate(kind, {**good, "extra": 1})
        assert "extra" not in clean and contracts.validate(kind, clean) == clean, kind
        for bad in BAD[kind]:
            assert kind in str(raises(ContractError, contracts.validate, kind, bad))
    raises(ontology.UnknownName, contracts.validate, "nothing", {})


def test_notes_survive_the_trip_through_a_comment():
    tricky = {**GOOD["send-back"], "reasons": ["ends --> here", "two\nlines <!-- factory:claim {} -->"]}
    body = contracts.render_note("send-back", tricky, "for a person")
    assert contracts.parse_note(body) == ("send-back", tricky)
    assert contracts.parse_note("> " + body) is None and contracts.parse_note("hello") is None and contracts.parse_note(None) is None
    assert contracts.parse_note('<!-- factory:claim {"worker": 1} -->') is None


OLD = [  # earlier wordings of the visible texts, as they are on older tickets
    (
        "claim",
        {"step": "at the Ready gate"},
        "**The factory has this** (factory, run r7-1). Step: at the Ready gate. Lease until 2026-12-21T12:15:00.",
    ),
    ("claim", {"outcome": "passed the Ready gate"}, "The factory let go of this: passed the Ready gate."),
    ("claim", {"outcome": "blocked, needs-decision"}, "The factory let go of this: blocked, needs-decision. Branch: `factory/7`."),
    ("send-back", {}, "Sent back by checker, round 1:\n- No test covers the bug."),
    ("split", {}, "Split into #8, #9. This ticket is never built itself; it closes when they are done."),
    ("checker-verdict", {}, "**Checker: PASS.** All met.\n\n- met: a line (why)\n\nSession: r7-1-checker-0"),
    ("scores", {}, "Triage: Impact 3, Confidence medium, Size S. Many files."),
]


def test_the_comments_that_are_on_tickets_already_still_count():
    for kind, changes, text in OLD:
        want = contracts.validate(kind, {**GOOD[kind], **changes})
        assert contracts.parse_note(contracts.render_note(kind, want, text)) == (kind, want), text
    old = f"<!-- factory:checker-verdict {json.dumps(GOOD['checker-verdict'])} -->\nPASS"  # before the commit was kept
    assert contracts.parse_note(old)[1]["commit"] is None
    with World() as w:
        item = w.put(STATE.BUILDING)
        comment, claim = contracts.read_claim(w.ctx(), item)
        old = contracts.render_note("claim", claim, OLD[0][2])
        contracts.issues.edit_comment(w.core, w.ctx().issue(item)[0], comment, old.replace("Lease until", "Until"))
        assert contracts.read_claim(w.ctx(), item) == (comment, claim)
        assert contracts.update_claim(w.ctx(), item, step="taken over") == {**claim, "step": "taken over"}


def test_only_the_factorys_own_identity_writes_a_note():
    app_id = int(APP_ID)
    person = {"login": "someone", "id": 9001, "type": "User"}
    others = [
        {},  # a person
        {"user": person, "performed_via_github_app": {"id": app_id}},  # a person who is signed in through the factory's App
        {"user": {"login": "github-actions[bot]", "id": 9002, "type": "Bot"}, "performed_via_github_app": {"id": app_id + 1}},
        {"user": None},  # a deleted user
    ]
    for identity, own in (("app", APP_BOT), ("machine-user", MACHINE_USER)):
        with World(identity=identity) as w:
            item = w.put(STATE.BUILDING)
            ctx = w.ctx()
            comment, claim = contracts.read_claim(ctx, item)
            assert w.server.comments[comment]["user"] == own and claim["worker"] == ctx.worker, identity
            sent = contracts.render_note("send-back", GOOD["send-back"], "a note")
            for who in others:
                w.post(item, sent, **who)
                w.post(item, contracts.render_note("claim", claim | {"worker": "another"}, "a note"), **who)
            assert contracts.notes(ctx, item, "send-back") == [] and contracts.read_claim(ctx, item) == (comment, claim), identity
            assert contracts.update_claim(ctx, item, step="taken over")["worker"] == ctx.worker
            mine = contracts.add_note(ctx, item, "send-back", GOOD["send-back"], "a note")
            assert [i for i, _ in contracts.notes(ctx, item, "send-back")] == [mine], identity


def test_a_claim_comment_says_what_happens_and_what_to_do():
    claim = contracts.validate("claim", GOOD["claim"])

    def text(outcome=None, frm=None, to=None, why="", fields=None, **changes):
        ending = {"from": frm, "to": to, "why": why, "fields": fields or {}, "via": None} if outcome else None
        return contracts.claim_text("factory-site.ticket.7", {**claim, "outcome": outcome, "ending": ending, **changes})

    for step in contracts.STEPS:
        assert "**The factory is working on this.** Now: " in text(step=step) and not words.JARGON.search(text(step=step))
    blocked = text("x", STATE.BUILDING, STATE.BLOCKED, "needs-decision: A or B?", {BLOCK_REASON: REASON.NEEDS_DECISION})
    assert "it needs a decision from you.**\n\nWhy: A or B?\n\nYour step: " in blocked and "to Ready on the board" in blocked, blocked
    assert "Why: too big\n" in text("x", STATE.BUILDING, STATE.BLOCKED, "outside-down: claude-down: too big")
    rethink = text("x", STATE.SHAPING, STATE.RETHINK, "idea-invalid: it exists already")
    assert "it exists already" in rethink and "idea-invalid" not in rethink and "`/rethink factory-site#7`" in rethink
    assert "ready to build" in text("passed the Ready gate", STATE.SHAPING, STATE.READY, "passed the Ready gate")
    assert "is split into #8, #9.**" in text("split into #8, #9", STATE.SHAPING, STATE.READY)
    assert "tries again" in text("the lease ran out", STATE.BUILDING, STATE.READY, "no heartbeat") and "Done" in text("done", to=STATE.DONE)
    assert "tries once more" in text("no title", STATE.SHAPING, STATE.SHAPING, "no title")
    for to in contracts.SCORED:
        assert "scored this idea" in text("triaged", STATE.INBOX, to)
    assert "waits" in text("Claude did not answer", STATE.SHAPING, error="claude-down")
    assert "Follow #3 instead" in text("merged into #3", STATE.INBOX, STATE.MERGED)
    assert "by a person" in text("a person closed it as duplicate", STATE.INBOX, STATE.MERGED)
    assert "a new comment below" in text(contracts.CUT_SHORT)
    assert "then merge its pull request lab/linkcheck#3." in text(step="checker", pr="lab/linkcheck#3")
    assert "merge" not in text(step="the builder is working", pr="lab/linkcheck#3")
    waits = text("the factory has no access to the code on GitHub (403)", STATE.SHAPING, error="needs-login")
    assert "the right to read the code" in waits and "nothing to do" not in waits, waits
    ended = f"Claude did not answer (OAuth token has expired; {contracts.LOG_IN}factory-login /x)"
    for said in (
        text(ended, STATE.SHAPING, error="claude-down"),
        text("x", STATE.BUILDING, STATE.BLOCKED, f"outside-down: claude-down: {ended}", {BLOCK_REASON: REASON.OUTSIDE_DOWN}),
    ):
        assert "Your step: Run the command" in said and "Nothing for now" not in said and "nothing to do" not in said, said
    raw = 'the session ended with an API error (exit 1, is_error \'True\', status 529): {"type": "result"}'
    assert contracts.brief(raw).endswith("status 529)") and contracts.brief(f"log: {Path.home()}/x") == "log: ~/x"
    assert contracts.brief(f"not logged in (exit 1); {contracts.LOG_IN}factory-login /x").endswith("factory-login /x")
    assert "starts again by itself" in text(contracts.NOT_BEGUN) and "stopped working" not in text(contracts.NOT_BEGUN)
    assert "<short" not in text(
        "x", STATE.BUILDING, STATE.BLOCKED, "keeps-failing: a/<short-name>.md", {BLOCK_REASON: REASON.KEEPS_FAILING}
    )
    assert "@someone" not in text("x", STATE.BUILDING, STATE.BLOCKED, "needs-decision: ask @someone", {BLOCK_REASON: REASON.NEEDS_DECISION})
    assert f"(its Worker): `{claim['worker']}`" in text()
    assert text("a person closed the issue").startswith("**The factory stopped working on this:** a person closed the issue.")


NOT_SAID = (  # strings in those files that no person is told: errors for the loop's log, and a claim's outcome
    "a stage module",
    "not filed yet, next tick",
    "a reply waits for the next tick",
    "the push failed, the next tick",
    "passed the Ready gate",
    "the lease ran out",
    ", lease ended ",
    "another loop had it first",
    "at the Ready gate",
)


def test_no_template_of_a_message_has_a_word_of_the_codes_own():
    found = []
    files = ("contracts", "buttons", "digest", "filing", "blocks", "claim", "gate", "config", "session")
    paths = [p for d in FOLDERS for p in [*(ROOT / d).glob("stages/*.py"), *(ROOT / d / f"{name}.py" for name in files)] if p.is_file()]
    assert {p.stem for p in paths} >= {*files, "alerts", "build"}
    for path in paths:
        nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
        docs = {id(n.value) for n in nodes if isinstance(n, ast.Expr)}
        texts = [
            n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str) and " " in n.value and id(n) not in docs
        ]
        found += [(path.name, t) for t in texts if words.JARGON.search(t) and not any(s in t for s in NOT_SAID)]
    assert not found, found
    made = [
        contracts.NOTHING,
        contracts.RUN_LOGIN,
        contracts.LET_IT_READ,
        *contracts.STEPS.values(),
        *contracts.SESSION_FAILED.values(),
        *contracts.FOUND_BY.values(),
    ]
    made += [r[k] for r in ontology.default().block_reasons.values() for k in ("in-words", "owner-step")]
    assert not [t for t in made if words.JARGON.search(t)]


def test_every_session_error_and_send_back_has_words():
    assert set(contracts.SESSION_FAILED) == set(contracts.ERRORS) and set(contracts.FOUND_BY) == set(contracts.SEND_BACK_BY)
    assert all(r["in-words"] and r["owner-step"] for r in ontology.default().block_reasons.values())
    assert [contracts.soon(s) for s in (5, 60, 300)] == ["within about a minute"] * 2 + ["within about 5 minutes"]


def test_pr_body_closes_only_its_ticket():
    with World() as w:
        ctx = w.ctx()
        body = contracts.pr_body(ctx, "factory-site.ticket.7", "Fix #3 again", "It fixes #4 and closes: lab/other#5.", "Resolved #6.")
        assert contracts.check_pr_body(body) == "lab/factory-site#7" and "fixes issue #4" in body
        contracts.pr_body(ctx, "factory-site.ticket.7", "x", "fixes GH-4", "closes:#5")
        for bad in (
            "",
            "Fixes it\n",
            body.replace("Closes lab/factory-site#7", "See lab/factory-site#7"),
            body + "\nfixes #9\n",
            "Closes lab/factory-site#7\n",
        ):
            raises(ContractError, contracts.check_pr_body, bad)


def test_level_is_0_or_1():
    with World() as w:
        assert contracts.level(w.ctx(), TARGET) == 1 and contracts.level(w.ctx(), "lab/new") == 0
        for bad in (2, None, True):
            raises(ContractError, contracts.level, w.ctx(levels=lambda repo, cfg, got=bad: got), TARGET)


def test_file_idea_and_the_drop_folder():
    with World() as w:
        ctx = w.ctx()
        item = filing.file_idea(ctx, GOOD["idea"], SOURCE.AGENT_IN_WORK, "factory-site.ticket.7")
        assert w.status(item) == STATE.INBOX and w.filed[0][1:] == (SOURCE.AGENT_IN_WORK, "factory-site.ticket.7")
        raises(ContractError, filing.file_idea, ctx, {"title": "x"}, SOURCE.YOU)
        raises(ontology.UnknownName, filing.file_idea, ctx, GOOD["idea"], "stranger")
        path = contracts.drop(ctx.home, "r7-1", GOOD["drop-file"])
        assert path == contracts.drop(ctx.home, "r7-1", GOOD["drop-file"]) and [p.name for p in path.parent.iterdir()] == ["r7-1.json"]
        (path.parent / "done").mkdir()
        path.rename(path.parent / "done" / path.name)
        contracts.drop(ctx.home, "r7-1", GOOD["drop-file"])  # filed already: not again
        assert not path.exists()
        raises(ContractError, contracts.drop, ctx.home, "../x", GOOD["drop-file"])
        raises(ContractError, contracts.drop, ctx.home, "r8", BAD["drop-file"][0])


# ---- ctx and the shared moves ----


def test_only_move_writes_the_status_fields():
    with World() as w:
        item = w.put(STATE.READY)
        for f in (status.STATUS, status.SINCE, status.CODE_STATUS):
            raises(ContractError, w.ctx().write_fields, item, {ROUNDS: 1, f: "Done"})
        assert w.gh.writes == []
        ctx = w.ctx()
        ctx.board()
        ctx.write_fields(item, {ROUNDS: 1})
        ctx.move(item, STATE.TAKEN, "claimed")
        w.advance(120)
        ctx.move(item, STATE.READY, "setup failed")
        assert w.events()[-1]["duration"] >= 120  # the time in the state it left
        ctx.move(item, STATE.TAKEN, "claimed")
        assert (ctx.board()[0].status, ctx.board()[0].fields[ROUNDS], ctx.board()[0].human_moved) == (STATE.TAKEN, 1, False)
        raises(status.IllegalTransition, ctx.move, item, STATE.DONE, "skip")


def test_fields_go_to_the_project_or_the_issue():
    with World() as w:
        item = w.put(STATE.READY)
        w.ctx().write_fields(item, {ROUNDS: 2, BLOCK_REASON: REASON.NEEDS_ACCESS, contracts.PRIORITY: "p1"})
        got = w.fields(item)
        assert (got[ROUNDS], got[BLOCK_REASON], got[contracts.PRIORITY], got["Status"]) == (2, "needs-access", "p1", "Ready")
        assert w.gh.writes == [(item, {ROUNDS: 2})]  # the project client never sees an issue field
        for _ in range(2):  # clearing an empty field is fine
            w.ctx().write_fields(item, {ROUNDS: None, BLOCK_REASON: None})
        assert not {ROUNDS, BLOCK_REASON} & set(w.fields(item)) and w.fields(item)[contracts.PRIORITY] == "p1"
        w.server.issue_fields.clear()
        raises(ContractError, w.ctx().write_fields, item, {BLOCK_REASON: REASON.NEEDS_ACCESS})


def test_time_in_state():
    with World() as w:
        item = w.put(STATE.READY)
        w.ctx().move(item, STATE.TAKEN, "claimed")
        moved = contracts.when(w.events()[-1]["ts"])
        w.advance(90)
        assert 80 < (w.ctx().now() - w.ctx().entered(item, STATE.TAKEN)).total_seconds() < 100
        w.gh.items[item]["Since"] = "2020-01-01"  # the board has only the day; the event knows better
        assert w.ctx().entered(item, STATE.TAKEN) == moved
        assert w.ctx().entered(item.replace("ticket", "idea"), STATE.TAKEN) == moved  # the same issue before it was shaped
        w.advance(60)
        events.write(item, "code", contracts.REVERT, STATE.DONE, STATE.TAKEN, "not a move a human may make")
        assert w.ctx().entered(item, STATE.TAKEN) == moved  # an undone drag does not restart the timer
        events.path().unlink()  # another machine: no events
        assert w.ctx().entered(item, STATE.TAKEN).isoformat() == "2020-01-02T00:00:00+00:00"
        w.gh.items[item]["Since"] = contracts.utcnow().date().isoformat()  # today: no timer runs early
        noon = contracts.utcnow()
        ctx = w.ctx(clock=lambda: noon)
        assert ctx.entered(item, STATE.TAKEN) == ctx.now()


def test_send_back_counts_once_whenever_it_is_killed():
    for dies_at in ("move", "write_fields", None):
        with World() as w:
            item = w.put(STATE.CHECKING)
            ctx = w.ctx()
            if dies_at:
                setattr(ctx, dies_at, lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
                raises(KeyboardInterrupt, contracts.send_back, ctx, item, "checker", ["no test"])
            if dies_at != "write_fields":  # still Checking: the stage runs again
                contracts.send_back(w.ctx(), item, "checker", ["no test"])
            got = contracts.feedback(w.ctx(), item)
            assert (got["round"], w.gh.items[item][ROUNDS], w.status(item)) == (1, 1, STATE.SENT_BACK), dies_at
            assert len(contracts.notes(w.ctx(), item, "send-back")) == 1


def test_block_sets_the_reason_and_lets_go():
    with World() as w:
        item = w.put(STATE.BUILDING)
        reset = GOOD["claim"]["lease_until"]
        contracts.block(w.ctx(), item, REASON.OUTSIDE_DOWN, "usage limit", error="usage-limit", retry_at=reset)
        claim = w.claim(item)
        assert w.fields(item)[BLOCK_REASON] == REASON.OUTSIDE_DOWN and w.gh.items[item][WORKER] is None
        assert (
            (claim["error"], claim["retry_at"], claim["session"]) == ("usage-limit", reset, None) and claim["outcome"] and claim["branch"]
        )
        assert not runner.beating(w.ctx(), claim)
        raises(ontology.UnknownName, contracts.block, w.ctx(), item, "bored", "x")


def killed_at_each_write(state, act, check, **cfg):
    """Run act(ctx, item) on an item in `state`, killed before its 1st, 2nd, ... write to GitHub; then tick, and check(w, item)."""
    for n in range(1, 40):
        with World(**cfg) as w:
            item, left = w.put(state), [n]
            send, write = w.core._send, w.gh.set_fields

            def count(left=left):
                left[0] -= 1
                if left[0] == 0:
                    raise KeyboardInterrupt

            def rest(method, path, *a, send=send, count=count, **k):
                if method != "GET":
                    count()
                return send(method, path, *a, **k)

            def fields(*a, write=write, count=count):
                count()
                return write(*a)

            w.core._send, w.gh.set_fields = rest, fields
            try:
                act(w.ctx(), item)
                finished = True
            except KeyboardInterrupt:
                finished = False
            w.core._send, w.gh.set_fields = send, write
            left[0] = -1
            check(w, item, n)
            if finished:
                return n
    raise AssertionError("never finished")


def test_block_survives_a_kill_at_any_write():
    def act(ctx, item):
        contracts.block(ctx, item, REASON.OUTSIDE_DOWN, "limit", error="usage-limit", retry_at="2030-01-01T00:00:00+00:00")

    def check(w, item, n):
        w.runner.hold = True  # killed before the first write, the build just goes on
        ticks(w, 1)
        if n == 1:
            assert w.status(item) == STATE.BUILDING and w.claim(item)["outcome"] is None
            return
        got = w.fields(item)
        assert (got["Status"], got[BLOCK_REASON], got.get(WORKER)) == (STATE.BLOCKED, REASON.OUTSIDE_DOWN, None), n
        assert w.claim(item)["retry_at"] and len(w.runner.started) == 1

    assert killed_at_each_write(STATE.BUILDING, act, check) > 3


def test_over_the_maximum_is_blocked_after_a_kill_at_any_write():
    def act(ctx, item):
        contracts.send_back(ctx, item, "checker", ["no test"])

    def check(w, item, n):
        w.runner.script("checker", failed_check("no test"))  # what the session said; asked again it says the same
        ticks(w, 3)
        got = w.fields(item)
        assert (got["Status"], got[ROUNDS], got.get(WORKER)) == (STATE.BLOCKED, 1, None), (n, got)
        assert len(contracts.notes(w.ctx(), item, "send-back")) == 1

    assert killed_at_each_write(STATE.CHECKING, act, check, max_rounds=0) > 4


def test_claiming_survives_a_kill_at_any_write():
    def check(w, item, n):
        w.runner.hold = True
        ticks(w, 2)
        claims = [c for _, c in contracts.notes(w.ctx(), item, "claim") if not c["outcome"]]
        assert w.status(item) == STATE.BUILDING and len(claims) == 1 and w.fields(item)[WORKER] == "factory", n

    assert killed_at_each_write(STATE.READY, STAGES["claim"].run, check) > 3


def test_the_gate_ending_survives_a_kill_at_any_write():
    after = []

    def act(ctx, item):
        assert contracts.take_claim(ctx, item, "shaping")
        contracts.end(ctx, item, "shaped", STATE.READY, "gate passed", via="Gate")

    def check(w, item, n):
        w.tick({})
        claim, got = contracts.read_claim(w.ctx(), item)[1], w.fields(item)
        after.append(w.status(item))
        if claim and claim["outcome"]:  # the ending was recorded, so it is finished
            assert w.status(item) == STATE.READY and not got.get(WORKER), (n, got)
        else:  # not yet: shaping runs again
            assert w.status(item) == STATE.SHAPING, (n, got)

    killed_at_each_write(STATE.SHAPING, act, check)
    assert STATE.SHAPING in after and after.count(STATE.READY) > 2, after  # killed on both sides of it
    with World() as w:
        item = w.put(STATE.SHAPING)
        raises(status.IllegalTransition, contracts.end, w.ctx(), item, "shaped", STATE.READY, "no gate")


def test_field_names_and_options_are_the_boards():
    spec = board_fields.spec()
    on_issue = {PRIORITY, SIZE, IMPACT, CONFIDENCE, VALUE, SOURCE_FIELD, BLOCK_REASON}
    assert set(contracts.ISSUE_FIELDS) == on_issue
    assert set(spec["project-fields"]) == {ROUNDS, WORKER, contracts.TARGET_REPO, status.SINCE, status.CODE_STATUS}
    assert contracts.SHAPER_PRIORITIES == ["p1", "p2", "p3"]


def test_block_refuses_a_state_code_may_not_block():
    with World() as w:
        for state in (STATE.INBOX, STATE.SHAPING):
            item = w.put(state)
            raises(status.IllegalTransition, contracts.block, w.ctx(), item, REASON.NEEDS_ACCESS, "x")
            assert BLOCK_REASON not in w.fields(item)


def test_two_loops_race_for_an_item():
    with World() as w:
        item = w.put(STATE.BLOCKED)  # it has a claim that is over
        old = w.claim(item)
        one, two = w.ctx(worker="one"), w.ctx(worker="two")
        real = two.write_fields

        def slow(i, fields):  # the other loop claims while this one is between its check and its comment
            two.write_fields = real
            assert contracts.take_claim(one, item, "claimed")["branch"] == old["branch"]
            real(i, fields)

        two.write_fields = slow
        assert contracts.take_claim(two, item, "claimed") is None
        assert w.claim(item)["worker"] == w.fields(item)[WORKER] == "one"
        raises(ContractError, contracts.update_claim, two, item, step="mine")
        raises(ContractError, contracts.end, two, item, "mine")
        contracts.update_claim(one, item, pr="lab/linkcheck#9")
        contracts.end(one, item, "blocked")
        assert w.claim(item)["pr"] == "lab/linkcheck#9"  # the last real claim, not the loser's
        contracts.take_claim(one, item, "again")
        assert contracts.take_claim(two, item, "claimed") is None  # held
        w.advance(1000)
        assert contracts.take_claim(w.ctx(worker="two"), item, "claimed")["worker"] == "two"  # the lease ran out


def test_claims_of_one_second_have_their_own_run_ids():
    """The run id names the session's folder: with a shared one, the second try is given the first try's session and its result."""
    with World() as w:
        item, now = w.put(STATE.SHAPING), contracts.utcnow()
        ctx, n = w.ctx(clock=lambda: now), 3000  # enough that ids with a short random part repeat
        assert len({contracts.new_claim(ctx, item, "shaping")["run_id"] for _ in range(n)}) == n


def test_a_failure_waits_before_the_next_try():
    with World() as w:
        item = w.put(STATE.SHAPING)
        contracts.take_claim(w.ctx(), item, "shaping", assignee="factory-bot")
        assert w.server.issues[("lab/factory-site", 1)]["assignees"]
        contracts.end(w.ctx(), item, "the login has ended", error="needs-login")
        assert (
            w.status(item) == STATE.SHAPING and WORKER not in w.fields(item) and not w.server.issues[("lab/factory-site", 1)]["assignees"]
        )
        assert contracts.take_claim(w.ctx(), item, "shaping") is None
        w.advance(1000)
        assert contracts.take_claim(w.ctx(), item, "shaping")


def test_a_split_parent_is_not_claimed():
    with World() as w:
        item = w.put(STATE.READY)
        contracts.add_note(w.ctx(), item, "split", GOOD["split"], "Split into #8 and #9")
        ticks(w, 2)
        assert contracts.is_split_parent(w.ctx(), item) and w.status(item) == STATE.READY


def test_a_usage_limit_holds_every_new_start():
    with World() as w:
        reset = contracts.iso(contracts.utcnow() + contracts.timedelta(hours=1))
        w.runner.script("builder", failure("usage-limit", reset))
        busy, waiting = w.put(STATE.BUILDING), w.put(STATE.READY)
        for _ in range(3):  # asked again and again: one event
            assert runner.poll_session(w.ctx(), w.claim(busy)["session"]).error == "usage-limit"
        assert contracts.iso(contracts.limited_until(w.ctx())) == reset and len(w.events()) == 1
        news = SimpleNamespace(on_event=lambda ctx, e: contracts.key(e["item"]))
        pipeline.start(w.ctx(), {"alerts": news})
        w.ctx().event("site.login.claude", "usage-limit", reset)
        assert w.tick({"alerts": news}).failed == []  # an event about no item reaches no hook
        ticks(w, 1)
        assert w.status(waiting) == STATE.READY
        w.advance(3700)
        assert contracts.limited_until(w.ctx()) is None
        assert runner.poll_session(w.ctx(), w.claim(busy)["session"]) and contracts.limited_until(w.ctx()) is None  # old news
        w.runner.script("builder", failure("usage-limit", "5pm"))
        got = runner.poll_session(w.ctx(), w.claim(w.put(STATE.BUILDING))["session"])
        assert got.retry_at is None and contracts.limited_until(w.ctx())


def test_only_the_owners_scores_count():
    scored = {**GOOD["idea"], "scores": {"impact": 5}}
    with World() as w:
        filing.file_idea(w.ctx(), scored, SOURCE.YOU)
        filing.file_idea(w.ctx(), scored, SOURCE.AGENT_IN_WORK)
        assert [i["scores"]["impact"] for i, *_ in w.filed] == [5, None]
    drop = {**GOOD["drop-file"], "ideas": [scored]}
    assert contracts.validate("drop-file", drop)["ideas"][0]["scores"]["impact"] == 5
    assert contracts.validate("drop-file", {**drop, "source": SOURCE.AGENT_IN_WORK})["ideas"][0]["scores"]["impact"] is None


def test_the_machine_keeps_its_name():
    with World() as w:
        first = w.ctx(host=None).host
        real, contracts.socket = contracts.socket, SimpleNamespace(gethostname=lambda: "renamed")
        try:
            assert w.ctx(host=None).host == first
        finally:
            contracts.socket = real


# ---- the ownership table ----


def table(heading):
    """The rows (lists of cells) of the first table under a heading of docs/pipeline.md."""
    part = DOC.read_text().split(f"## {heading}\n", 1)[1].split("\n## ")[0]
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in part.splitlines() if line.startswith("|")]
    return rows[2:]


def code_moves():
    """(from, to) of every move code may make; through the Ready gate counts as one move."""
    o = ontology.default()
    pairs = {(t["from"], t["to"]) for t in o.transitions if t["mover"] == "code"}
    return pairs | {(a, d) for a, b in pairs for c, d in pairs if b == c and b in o.steps}


def test_ownership_table_matches_the_ontology():
    o, legal, rows = ontology.default(), code_moves(), table("Who owns which state")
    owner = {state: module for state, module, *_ in rows}
    assert len(owner) == len(rows), "a state is listed twice"
    assert set(owner) == {s for s, d in o.states.items() if not d.get("terminal")}, "a state with no owner, or an end with one"
    for state, module, reads, writes, may_set in rows:
        assert module and reads and writes, state
        for to in may_set.split(", "):
            assert (state, to) in legal, f"{module}: {state} -> {to} is not a move code may make"
    for module, _, _, moves in table("Hooks: work that belongs to no state"):
        for move in filter(None, moves.split(", ")):
            assert tuple(move.split(" -> ")) in legal, f"{module}: {move} is not a move code may make"


def test_hook_table_is_in_the_order_hooks_run():
    listed = [row[0] for row in table("Hooks: work that belongs to no state")]
    assert tuple(listed[: len(pipeline.HOOK_ORDER)]) == pipeline.HOOK_ORDER
    assert {"timeouts", "claim", "shaping", "alerts", "bot"} <= set(listed)
    assert listed.index("timeouts") < listed.index("claim")


def test_real_and_stub_stages_follow_the_table():
    owner = {state: module for state, module, *_ in table("Who owns which state")}
    for name, mod in {**STAGES, **pipeline.discover()}.items():
        for state in getattr(mod, "handles", []):
            assert owner[state] == name, f"{name} handles {state}, the table says {owner[state]}"


# ---- an item in any state, and the walk ----


def test_put_an_item_in_any_state():
    with World() as w:
        for state in ontology.default().states:
            item = w.put(state)
            assert w.status(item) == state
            claim = w.claim(item)
            if state in (STATE.CHECKING, STATE.CI, STATE.MERGING, STATE.YOUR_MERGE, STATE.SENT_BACK):
                repo, number = contracts.parse_ref(claim["pr"])
                closes = contracts.check_pr_body(w.server.pulls[(repo, number)]["body"])
                assert contracts.parse_ref(closes) == w.ctx().issue(item)
            if state == STATE.BUILDING:
                assert runner.poll_session(w.ctx(), claim["session"]).ok
            if state == STATE.SENT_BACK:
                assert contracts.feedback(w.ctx(), item)["reasons"]
        assert w.gh.writes == [] or all("Status" not in fields for _, fields in w.gh.writes)


def test_walk_from_ready_to_done():
    with World() as w:
        item = w.put(STATE.READY)
        w.runner.script("checker", failed_check())
        path = [w.status(item)]
        for _ in range(20):
            ticks(w, 1)
            if w.status(item) != path[-1]:
                path.append(w.status(item))
            if path[-1] == STATE.CI and not w.server.check_runs:
                w.checks(item, "success")
        want = "Ready Taken Building Checking Sent-back Building Checking CI Merging Done"
        assert [s.replace(" ", "-") for s in path] == want.split(), path
        assert (
            w.server.issues[("lab/factory-site", 1)]["state_reason"] == "completed"
            and len(w.server.merged) == 1
            and len(w.server.pulls) == 1
        )
        assert [e["to"] for e in w.events()] == path[1:]  # one event per move
        assert w.gh.items[item][ROUNDS] == 1 and w.claim(item)["outcome"] == "done"


def test_too_many_rounds_block():
    with World(max_rounds=1) as w:
        item = w.put(STATE.READY)
        w.runner.script("checker", failed_check(), failed_check("Still no test."))
        ticks(w, 12)
        assert w.status(item) == STATE.BLOCKED and w.fields(item)[BLOCK_REASON] == REASON.KEEPS_FAILING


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
