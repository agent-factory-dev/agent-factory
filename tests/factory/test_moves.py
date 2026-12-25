"""Human card moves (control/stages/moves.py): allowed ones kept, the rest put back with a comment, a close mirrored as Dropped.
Run: `tests/run-all.sh --noclaude v1_moves` (tests/test_v1_moves.sh runs this file)."""

import json
import os
import re
import signal
import sys
import types
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
import github
from control import board_fields, contracts, events, ontology, pipeline, status
from control.contracts import BLOCK_REASON, PRIORITY, REASON, ROUNDS, STATE, WORKER
from delivery import runner
from github import fields as gh_fields
from github import issues, pulls
from tests.factory.stubs import CLAIMED, ORG, STAGES, TARGET, WORK, World
from tests.factory.test_filing import built

ONTO = ontology.default()
FOUND = {"moves": pipeline.discover()["moves"]}
ENDS = [s for s, d in ONTO.states.items() if d.get("terminal")]
LIVE = [s for s in ONTO.states if s not in ENDS]
ROWS = {t["id"]: t for t in ONTO.transitions}
LINE = [STATE.READY, *CLAIMED, STATE.BLOCKED]  # where a ticket gets built
LISTED = [ROWS[str(i)] for mv in ONTO.human_moves.values() for i in mv["transitions"]]
DRAGS = [(t["from"], t["to"]) for t in LISTED if t["mover"] == "human"]  # the others (merge) are done on the PR, not on the card


def tick(w, found=FOUND):
    r = w.tick(found)
    assert r.failed == [], r.failed


def marker(w, item):
    return w.gh.items[item].get("Code status")


def said(w, item):
    """The comments a person reads: not the ones that carry the factory's data."""
    found = [c["body"] for c in issues.comments(w.core, WORK, contracts.key(item)[1])]
    return [c for c in found if contracts.parse_note(c) is None]


def close(w, item, reason="not_planned"):
    issues.close(w.core, WORK, contracts.key(item)[1], reason)


def moves(w):
    return [(e["who"], e["what"], e["from"], e["to"]) for e in w.events()]


def undone(*drags):
    """Drag one card per (frm, to); each must be back after one tick, with one comment and one event. Returns the comments."""
    with World() as w:
        cards = [(w.put(frm), frm, to) for frm, to in drags]
        before = {item: (dict(w.gh.items[item]), w.claim(item)) for item, _, _ in cards}
        log = len(moves(w))
        for item, _, to in cards:
            w.drag(item, to)
        tick(w)
        tick(w)  # nothing more to do
        for item, frm, to in cards:
            assert (w.gh.items[item], w.claim(item)) == before[item], (frm, to)  # the work itself goes on
            (comment,) = said(w, item)
            assert "\n" not in comment and frm in comment and to in comment, comment
        assert w.runner.stopped == []
        assert moves(w)[log:] == [("code", "revert", to, frm) for _, frm, to in cards]
        return [said(w, item)[0] for item, _, _ in cards]


def test_every_allowed_drag_is_kept():
    assert len(DRAGS) > 5
    for frm, to in DRAGS:
        with World() as w:
            item = w.put(frm)
            w.drag(item, to)
            log = moves(w)
            tick(w)
            tick(w)
            assert w.status(item) == marker(w, item) == to and said(w, item) == [], (frm, to)
            ((who, what, a, b),) = moves(w)[len(log) :]
            assert (who, a, b) == ("human", frm, to) and what in ROWS
            assert not w.fields(item).get(BLOCK_REASON)


def test_every_other_drag_is_put_back_with_a_comment():
    undone(*((frm, to) for frm in ONTO.states for to in ONTO.states if frm != to and (frm, to) not in DRAGS))


def test_building_to_done_says_what_is_allowed():
    building, ready, merge, done = undone(
        (STATE.BUILDING, STATE.DONE), (STATE.READY, STATE.TAKEN), (STATE.YOUR_MERGE, STATE.DONE), (STATE.DONE, STATE.BUILDING)
    )
    assert building == (
        "The factory moved this card back to Building, because a card cannot go from Building to Done by hand. "
        "What you can do from here: close the issue as not planned."
    )
    assert "move it to Backlog, or move it to Parked, or close" in ready
    assert "merge the PR" in merge and "is final" in done


def test_in_flight_to_ready_is_put_back():
    undone(*((frm, STATE.READY) for frm in CLAIMED))


def test_drags_into_the_factorys_own_states_are_put_back():
    for to in (STATE.TAKEN, STATE.CHECKING, STATE.CI, STATE.MERGING):
        undone(*((frm, to) for frm in ONTO.states if frm != to))


def test_a_status_set_or_cleared_by_hand():
    with World() as w:
        new, cleared, untouched = w.put(STATE.READY), w.put(STATE.BUILDING), w.put(STATE.READY)
        w.gh.items[new]["Code status"] = None  # code never wrote it
        w.drag(cleared, None)
        w.gh.items[untouched] = {}  # another team's issue on the same board
        close(w, untouched)
        tick(w)
        assert (w.status(new), marker(w, new)) == (None, None) and "took this card out of Ready again" in said(w, new)[0]
        assert w.status(cleared) == STATE.BUILDING and "no Status" in said(w, cleared)[0]
        assert w.gh.items[untouched] == {} and said(w, untouched) == []


def test_a_close_for_any_reason_is_dropped_from_any_live_state():
    for state, reason in [(s, r) for s in LIVE for r in issues.CLOSE_REASONS]:
        if state not in LINE and reason != "not_planned":
            continue  # an Idea: the test after the next
        with World() as w:
            w.runner.hold = True
            item = w.put(state)
            session = (w.claim(item) or {}).get("session")
            log = moves(w)
            close(w, item, reason)
            tick(w)
            tick(w)
            assert w.status(item) == marker(w, item) == STATE.DROPPED and said(w, item) == [], (state, reason)
            assert moves(w)[len(log) :] == [("human", "close", state, STATE.DROPPED)]
            assert w.runner.stopped == ([session["workdir"]] if session else [])
            assert not w.gh.items[item].get(WORKER) and not w.fields(item).get(BLOCK_REASON)
            if state in CLAIMED:
                claim = w.claim(item)
                assert claim["outcome"] and claim["session"] is None and claim["branch"]


def test_nothing_is_built_or_merged_after_a_close():
    for state, reason in [(s, r) for s in (STATE.READY, *CLAIMED) for r in issues.CLOSE_REASONS]:
        with World() as w:
            w.runner.hold = True
            item = w.put(state)
            if w.claim(item) and w.claim(item)["pr"]:
                w.checks(item, "success")
            if state == STATE.CHECKING:
                tick(w, STAGES)  # the checker runs
                assert w.claim(item)["session"]
            started = [workdir for _, workdir in w.runner.started]
            close(w, item, reason)
            w.runner.hold = False  # a session that went on would end well now
            for _ in range(8):
                tick(w, STAGES | FOUND)
            assert w.status(item) == STATE.DROPPED and w.server.merged == [], (state, reason)
            assert [workdir for _, workdir in w.runner.started] == started == w.runner.stopped, (state, reason)


def test_an_idea_closed_for_another_reason_than_not_planned_is_left_to_its_stage():
    with World() as w:
        items = [(w.put(state), state, reason) for state in LIVE if state not in LINE for reason in ("completed", "duplicate")]
        for item, _, reason in items:
            close(w, item, reason)
        tick(w)
        assert [w.status(item) for item, *_ in items] == [state for _, state, _ in items] and moves(w) == []


def test_a_close_wins_over_a_drag():
    with World() as w:
        dragged, dropped = w.put(STATE.BUILDING), w.put(STATE.DROPPED)
        w.drag(dragged, STATE.DONE)
        close(w, dragged, "completed")
        w.drag(dropped, STATE.INBOX)  # an old close is no reason to skip the comment
        tick(w)
        assert w.status(dragged) == marker(w, dragged) == STATE.DROPPED and said(w, dragged) == []
        assert moves(w)[:2] == [("code", "revert", STATE.DONE, STATE.BUILDING), ("human", "close", STATE.BUILDING, STATE.DROPPED)]
        assert "closed" in w.events()[0]["why"]
        assert w.status(dropped) == STATE.DROPPED and len(said(w, dropped)) == 1


def test_a_ticket_closed_by_its_merged_pr_is_left_to_the_stage_that_looks_for_it():
    for state in (STATE.CI, STATE.MERGING, STATE.YOUR_MERGE):
        with World() as w:
            item = w.put(state)
            pulls.squash_merge(w.core, *contracts.parse_ref(w.claim(item)["pr"]))
            close(w, item, "completed")
            before = dict(w.gh.items[item]), w.claim(item)
            tick(w)
            assert (w.gh.items[item], w.claim(item)) == before and moves(w) == [], state


def test_a_pr_that_a_person_merges_in_any_other_state_ends_the_ticket_done():
    for state in (STATE.READY, STATE.TAKEN, STATE.BUILDING, STATE.SENT_BACK, STATE.CHECKING, STATE.BLOCKED):
        for reason in ("completed", "not_planned"):
            with World() as w:
                w.runner.hold = True
                item = w.put(STATE.BLOCKED if state == STATE.READY else state)
                if state == STATE.READY:  # sent on from Blocked
                    w.ctx().write_fields(item, {BLOCK_REASON: None})
                    w.gh.items[item] |= {"Status": state, "Code status": state}
                if state == STATE.CHECKING:
                    tick(w, STAGES)
                comment, claim = contracts.read_claim(w.ctx(), item)
                if not claim["pr"]:  # opened in an earlier round
                    pr = pulls.open_pr(w.core, TARGET, claim["branch"], "main", "Lines", f"Closes {WORK}#1")
                    contracts.save_claim(w.ctx(), item, claim | {"pr": f"{TARGET}#{pr['number']}"}, comment)
                pulls.squash_merge(w.core, *contracts.parse_ref(w.claim(item)["pr"]))
                close(w, item, reason)
                started = [workdir for _, workdir in w.runner.started]
                for _ in range(3):
                    tick(w, STAGES | FOUND)
                assert w.status(item) == marker(w, item) == STATE.DONE and moves(w)[-1] == ("human", "close", state, STATE.DONE), state
                assert w.claim(item)["outcome"] and not w.gh.items[item].get(WORKER) and not w.fields(item).get(BLOCK_REASON)
                assert [workdir for _, workdir in w.runner.started] == started == w.runner.stopped and len(w.server.pulls) == 1, state


def test_a_ticket_whose_pr_is_gone_can_be_closed():
    with World() as w:
        item = w.put(STATE.CI)
        w.server.pulls.clear()
        close(w, item, "completed")
        tick(w)
        assert w.status(item) == STATE.DROPPED


def test_a_close_as_not_planned_works_while_github_does_not_show_the_pr():
    for reason, end in (("not_planned", STATE.DROPPED), ("completed", STATE.SENT_BACK)):
        with World() as w:
            item = w.put(STATE.SENT_BACK)
            close(w, item, reason)
            w.server.routes.insert(0, ("GET", re.compile(r".*/pulls/\d+$"), lambda *_: (403, {"message": "Forbidden"})))
            failed = w.tick(FOUND).failed
            assert w.status(item) == end and bool(failed) == (reason == "completed"), reason
            del w.server.routes[0]
            tick(w)
            assert w.status(item) == STATE.DROPPED, reason


def split_parent(w, *children):
    """A split parent in Ready with a child in each of these states."""
    parent, numbers = w.put(STATE.READY), [contracts.key(w.put(state))[1] for state in children]
    contracts.add_note(w.ctx(), parent, "split", {"children": numbers}, "Split")
    return parent


def test_a_split_parent_is_dropped_only_while_a_child_is_not_done():
    with World() as w:  # closed by the merge stage, which was killed before it could move the card
        parent = split_parent(w, STATE.DONE, STATE.DONE)
        close(w, parent, "completed")
        tick(w)
        assert w.status(parent) == STATE.READY
        tick(w, FOUND | {"merge": pipeline.discover()["merge"]})
        assert w.status(parent) == STATE.DONE and [(e["what"], e["to"]) for e in w.events()] == [("21", STATE.DONE)]
    with World() as w:
        parent = split_parent(w, STATE.DONE, STATE.BUILDING)
        close(w, parent, "completed")
        tick(w)
        assert w.status(parent) == STATE.DROPPED
    with World() as w:  # out of Ready, where the merge stage does not look
        parent = split_parent(w, STATE.DONE)
        w.drag(parent, STATE.PARKED)
        tick(w)
        close(w, parent)
        tick(w)
        assert w.status(parent) == STATE.DROPPED


def test_merging_the_pr_and_changing_the_priority_are_left_alone():
    with World() as w:
        item = w.put(STATE.YOUR_MERGE)
        pulls.squash_merge(w.core, *contracts.parse_ref(w.claim(item)["pr"]))
        close(w, item, "completed")  # GitHub closes the ticket the PR names
        w.ctx().write_fields(item, {PRIORITY: "p0"})
        before = w.fields(item)
        tick(w)
        assert w.fields(item) == before and before[PRIORITY] == "p0" and said(w, item) == []
        tick(w, STAGES | FOUND)
        assert w.status(item) == STATE.DONE


def test_a_card_moved_again_since_the_board_was_read_is_judged_as_it_is_now():
    with World() as w:
        item = w.put(STATE.BACKLOG)
        w.drag(item, STATE.BUILDING)
        ctx = w.ctx()
        ctx.board()
        w.drag(item, STATE.PARKED)
        FOUND["moves"].on_tick(ctx)
        assert w.status(item) == marker(w, item) == STATE.PARKED and said(w, item) == []


def test_a_kept_move_lets_go_of_the_session_that_was_running():
    with World() as w:
        w.runner.hold = True
        item, ctx = w.put(STATE.INBOX), w.ctx()
        claim = contracts.take_claim(ctx, item, "triage")
        workdir = runner.session_dir(ctx, claim["run_id"], "triager", 0)
        contracts.update_claim(ctx, item, session=runner.start_session(ctx, "triager", "score it", workdir))
        w.drag(item, STATE.PARKED)
        tick(w)
        assert w.status(item) == STATE.PARKED and w.claim(item)["outcome"] and w.runner.stopped == [str(workdir)]
        assert not w.gh.items[item].get(WORKER)


TAKING = FOUND | {"claim": pipeline.discover()["claim"]}


def unblocked(w, error, retry_at=None):
    """A ticket that was Blocked after a failed session, then moved to Ready by a person."""
    item = w.put(STATE.BUILDING)
    contracts.block(w.ctx(), item, REASON.NEEDS_DECISION, "which one?", error=error, retry_at=retry_at)
    assert w.claim(item)["retry_at"]  # the claim says to wait
    w.drag(item, STATE.READY)
    return item


def test_a_ticket_that_a_person_unblocks_is_taken_at_once():
    with World() as w:
        item = unblocked(w, "timeout")
        tick(w, TAKING)
        assert w.status(item) == STATE.TAKEN


def test_a_usage_limit_in_force_still_holds_an_unblocked_ticket():
    with World() as w:
        reset = contracts.iso(w.ctx().now() + timedelta(hours=1))
        w.ctx().event(contracts.LOGIN, contracts.USAGE_LIMIT, reset)
        item = unblocked(w, contracts.USAGE_LIMIT, reset)
        tick(w, TAKING)
        assert w.status(item) == STATE.READY and w.claim(item)["retry_at"] == reset
        w.advance(3601)
        tick(w, TAKING)
        assert w.status(item) == STATE.TAKEN


def test_no_stage_acts_on_an_invalid_drag():
    with World() as w:
        w.runner.hold = True
        item = w.put(STATE.BUILDING)
        w.drag(item, STATE.MERGING)
        tick(w, STAGES | FOUND)
        assert w.status(item) == STATE.BUILDING and w.server.merged == []


def test_dragging_again_is_put_back_again():
    with World() as w:
        item = w.put(STATE.BUILDING, **{ROUNDS: 1})
        for to in (STATE.DONE, STATE.DONE, STATE.READY):
            w.drag(item, to)
            tick(w)
            assert w.status(item) == STATE.BUILDING
        assert len(said(w, item)) == 3 and [m[2] for m in moves(w)] == [STATE.DONE, STATE.DONE, STATE.READY]


def test_one_bad_card_does_not_stop_the_others():
    with World() as w:
        bad, good = w.put(STATE.BUILDING), w.put(STATE.BUILDING)
        w.gh.items[bad]["Code status"] = "Nowhere"
        w.drag(good, STATE.DONE)
        ((what, e),) = w.tick(FOUND).failed
        assert what == "moves.on_tick" and bad in str(e) and "Nowhere" in str(e)
        assert w.status(good) == STATE.BUILDING


def test_a_claim_held_elsewhere_is_waited_for():
    with World() as w:
        item = w.put(STATE.BUILDING)
        close(w, item)
        there = lambda: pipeline.tick(w.ctx(host="other"), FOUND)
        assert there().failed and w.status(item) == STATE.BUILDING
        w.advance(w.cfg["limits_seconds"]["lease"] + 1)
        assert there().failed == [] and w.status(item) == STATE.DROPPED


def killed_at_each_write(state, act):
    """Yield (world, item) after a tick that was killed before its 1st, 2nd, ... write to GitHub, and one more whole tick."""
    for n in range(1, 40):
        with World() as w:
            w.runner.hold = True
            item, left = w.put(state), [n]
            act(w, item)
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
                w.tick(FOUND)
                finished = True
            except KeyboardInterrupt:
                finished = False
            w.core._send, w.gh.set_fields = send, write
            tick(w)
            tick(w)
            yield w, item
            if finished:
                assert n > 2  # it was killed at least twice
                return
    raise AssertionError("never finished")


def test_a_kill_at_any_write_is_put_right_by_the_next_tick():
    for w, item in killed_at_each_write(STATE.BUILDING, lambda w, item: w.drag(item, STATE.DONE)):
        assert w.status(item) == marker(w, item) == STATE.BUILDING and len(said(w, item)) == 1
    for w, item in killed_at_each_write(STATE.BUILDING, lambda w, item: close(w, item, "completed")):
        assert w.status(item) == marker(w, item) == STATE.DROPPED
        assert w.claim(item)["outcome"] and not w.gh.items[item].get(WORKER) and len(w.runner.stopped) >= 1
    for w, item in killed_at_each_write(STATE.BLOCKED, lambda w, item: w.drag(item, STATE.READY)):
        assert w.status(item) == marker(w, item) == STATE.READY
        assert not w.fields(item).get(BLOCK_REASON) and said(w, item) == []


# ---- a move cut short between its own writes ----


def die_in(item, client, steps, act):
    """Run `act` in a process of its own that is killed (SIGKILL) after `steps` steps; a step is one field written to GitHub, or the
    event. Returns (was it killed, the project fields GitHub then holds). The fake GitHub is in memory, so the child hands them over."""
    left, note = [steps], events.path().parent.parent / "github.json"

    def counted(real):
        def step(*a, **k):
            if left[0] == 0:
                note.write_text(json.dumps(client.get_fields(item)))
                os.kill(os.getpid(), signal.SIGKILL)
            left[0] -= 1
            return real(*a, **k)

        return step

    pid = os.fork()
    if pid == 0:
        try:
            for module, name in ((gh_fields, "set_item_value"), (gh_fields, "clear_item_value"), (events, "write")):
                setattr(module, name, counted(getattr(module, name)))
            act()
            counted(lambda: None)()  # killed after the last step too, before `act`'s caller goes on
            os._exit(0)
        finally:
            os._exit(1)
    code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    assert code in (0, -signal.SIGKILL), code
    return code != 0, json.loads(note.read_text()) if code else None


def after_a_kill(steps, start, act, closed=False, then=lambda w, item: None, found=FOUND):
    """(world, item, was it killed) after `act` was killed at that step, `then` happened, and the factory started again."""
    w = World()
    with w:
        built(w)
        client = github.connect(w.core, ORG, board_fields.spec()["title"])
        item = f"factory-site.ticket.{issues.create(w.core, WORK, 'Lines', 'text', 'Bug')['number']}"
        client.set_fields(item, {"Since": "2026-12-01", **start})
        w.board = lambda: [contracts.BoardItem(item, client.get_fields(item))]
        if closed:
            close(w, item)
        killed, left = die_in(item, client, steps, lambda: act(item))
        if killed:
            client.set_fields(item, {f: left.get(f) for f in ("Status", "Code status", "Since")})
            then(w, item)
        assert pipeline.start(w.ctx(), found).failed == []
        for _ in range(3):
            assert pipeline.tick(w.ctx(), found).failed == [], steps
        yield w, item, client.get_fields(item), killed


TODAY = lambda: contracts.utcnow().date().isoformat()


def moving(frm, to):
    """The moves stage, and a stage that makes this move again when the board still says `frm`."""
    again = types.SimpleNamespace(handles=[frm], run=lambda ctx, item: ctx.move(item, to, "test"))
    return FOUND | {"again": again}


def test_a_move_killed_between_its_writes_is_completed_once():
    # the second move is also one that a person may make: it must not be logged as theirs
    for frm, to in ((STATE.READY, STATE.TAKEN), (STATE.INBOX, STATE.BACKLOG)):
        start = {"Status": frm, "Code status": frm}
        for steps in range(5):  # before Status, Code status, Since and the event, and after the event
            act = lambda item, to=to: status.set_status(item, to, "test")
            for w, item, got, killed in after_a_kill(steps, start, act, found=moving(frm, to)):
                assert killed and (got["Status"], got["Code status"], got["Since"]) == (to, to, TODAY()), (steps, got)
                assert said(w, item) == [], (steps, said(w, item))
                assert [(who, a, b) for who, _, a, b in moves(w)] == [("code", frm, to)], (steps, moves(w))


def test_the_other_status_writes_killed_between_their_writes_are_completed_once():
    dragged = {"Status": STATE.BUILDING, "Code status": STATE.DONE}
    kept = {"Status": STATE.PARKED, "Code status": STATE.READY}
    open_ = {"Status": STATE.BUILDING, "Code status": STATE.BUILDING}
    cases = [  # (board, call, is the issue closed, its steps, the state it ends in, the event)
        (dragged, status.revert, False, 2, STATE.DONE, ("code", "revert", STATE.BUILDING, STATE.DONE)),
        (kept, status.accept_human_move, False, 3, STATE.PARKED, ("human", STATE.READY, STATE.PARKED)),
        (open_, status.mirror_close, True, 4, STATE.DROPPED, ("human", "close", STATE.BUILDING, STATE.DROPPED)),
    ]
    for start, act, closed, count, end, event in cases:
        for steps in range(count + 1):
            for w, item, got, killed in after_a_kill(steps, start, act, closed):
                assert killed and got["Status"] == got["Code status"] == end, (end, steps, got)
                ((who, what, a, b),) = moves(w)
                assert (who, what, a, b) == event or (who, a, b) == event, (end, steps, moves(w))
                assert len(said(w, item)) == (act is status.revert and steps == 0), (end, steps)


def test_a_person_who_moves_the_card_while_the_factory_is_down_is_still_heard():
    start = {"Status": STATE.INBOX, "Code status": STATE.INBOX}
    act = lambda item: status.set_status(item, STATE.BACKLOG, "test")
    for steps in range(5):
        drag = lambda w, item: github.client().set_fields(item, {"Status": STATE.PARKED})
        for w, item, got, killed in after_a_kill(steps, start, act, then=drag):
            assert killed and got["Status"] == got["Code status"] == STATE.PARKED and said(w, item) == [], (steps, got)
            whole = [("code", STATE.INBOX, STATE.BACKLOG), ("human", STATE.BACKLOG, STATE.PARKED)]  # the marker had landed
            cut = [("human", STATE.INBOX, STATE.PARKED)]  # GitHub shows no trace of the code's move
            assert [(who, a, b) for who, _, a, b in moves(w)] == (whole if steps >= 2 else cut), (steps, moves(w))


def test_a_move_another_process_is_writing_is_left_to_it():
    with World() as w:
        item = w.put(STATE.READY)
        write, seen = w.gh.set_fields, []

        def halfway(name, fields):
            w.gh.set_fields = write
            write(name, {"Status": fields["Status"]})
            tick(w)  # the loop, while the other process is between two writes
            seen.append((w.status(item), marker(w, item), said(w, item)))
            write(name, fields)

        w.gh.set_fields = halfway
        status.set_status(item, STATE.TAKEN, "test")
        assert seen == [(STATE.TAKEN, STATE.READY, [])]
        tick(w)
        assert w.status(item) == marker(w, item) == STATE.TAKEN and len(moves(w)) == 1


def cut_after_status(w, item, to, stop=KeyboardInterrupt):
    """The factory's move of the item to `to`, stopped after its first field. The undo does not come either."""
    write, frm = w.gh.set_fields, w.status(item)

    def dies(name, fields):
        if fields.get("Status") == to:
            write(name, {"Status": to})
        raise stop("stopped")

    w.gh.set_fields = dies
    try:
        status.set_status(item, to, "test")
        raise AssertionError("not stopped")
    except stop:
        pass
    w.gh.set_fields = write
    assert (w.status(item), marker(w, item)) == (to, frm)


def test_a_cut_move_that_cannot_be_finished_yet_waits_and_the_other_cards_go_on():
    with World() as w:
        cut, dragged = w.put(STATE.READY), w.put(STATE.BUILDING)
        cut_after_status(w, cut, STATE.TAKEN)
        w.drag(dragged, STATE.DONE)
        write = w.gh.set_fields

        def down(name, fields):
            if name == cut:
                raise RuntimeError("GitHub is down")
            write(name, fields)

        w.gh.set_fields = down
        assert len(w.tick(FOUND).failed) == 1
        assert w.status(dragged) == STATE.BUILDING and w.status(cut) == STATE.TAKEN and said(w, cut) == []
        w.gh.set_fields = write
        tick(w)
        assert w.status(cut) == marker(w, cut) == STATE.TAKEN and said(w, cut) == []
        assert [(who, a, b) for who, _, a, b in moves(w)] == [("code", STATE.DONE, STATE.BUILDING), ("code", STATE.READY, STATE.TAKEN)]


def test_a_failed_move_whose_undo_failed_is_undone_at_the_next_tick():
    with World() as w:
        item = w.put(STATE.BLOCKED)
        before = dict(w.gh.items[item])
        cut_after_status(w, item, STATE.READY, RuntimeError)
        tick(w)
        assert w.gh.items[item] == before and w.fields(item)[BLOCK_REASON] and moves(w) == [] and said(w, item) == []


def test_a_failed_gate_killed_at_any_step_is_logged_once():
    """Shaping stays Shaping: the ending in the claim makes the move again (contracts.settle), the moves stage must not make it too."""
    for steps in range(5):
        with World() as w:
            item, ctx = w.put(STATE.SHAPING), w.ctx()
            w.gh.items[item]["Since"] = "2026-12-01"
            contracts.take_claim(ctx, item, "shaping")
            left, write, log = [steps], w.gh.set_fields, events.write

            def step(real, *a, left=left):
                if left[0] == 0:
                    raise KeyboardInterrupt
                left[0] -= 1
                return real(*a)

            def one_by_one(name, fields, write=write, step=step):
                for f, v in fields.items():
                    step(write, name, {f: v})

            w.gh.set_fields, events.write = one_by_one, lambda *a, log=log, step=step: (step(log, *a), step(lambda: None))[0]
            try:
                contracts.end(ctx, item, "the gate refused it", STATE.SHAPING, "the gate refused it", via="Gate")
                raise AssertionError("not killed")
            except KeyboardInterrupt:
                pass
            finally:
                w.gh.set_fields, events.write = write, log
            for paused in (True, False, False):
                w.cfg["paused"] = paused
                tick(w)
            assert w.status(item) == marker(w, item) == STATE.SHAPING and not w.gh.items[item].get(WORKER)
            assert moves(w) == [("code", "17", STATE.SHAPING, STATE.SHAPING)], (steps, moves(w))


def test_a_cut_move_is_finished_at_the_restart_of_a_paused_factory():
    with World(paused=True) as w:
        item = w.put(STATE.READY)
        cut_after_status(w, item, STATE.TAKEN)
        dragged = w.put(STATE.BUILDING)
        w.drag(dragged, STATE.DONE)
        tick(w)
        assert w.status(item) == marker(w, item) == STATE.TAKEN and len(moves(w)) == 1
        assert w.status(dragged) == STATE.DONE  # judged once the factory runs again


def test_the_records_of_another_org_are_left_alone():
    with World() as w:
        item = w.put(STATE.READY)
        cut_after_status(w, item, STATE.TAKEN)
        w.gh.org = "other"
        assert status.unfinished() == [] and status.finish(item) is None
        w.gh.org = ORG
        tick(w)
        assert w.status(item) == marker(w, item) == STATE.TAKEN and len(moves(w)) == 1


def test_a_damaged_record_does_not_stop_the_other_cards():
    with World() as w:
        dragged = w.put(STATE.BUILDING)
        cut_after_status(w, w.put(STATE.READY), STATE.TAKEN)
        (record,) = events.path().parent.rglob("card-*.json")
        record.write_text("")
        w.drag(dragged, STATE.DONE)
        tick(w)
        assert w.status(dragged) == STATE.BUILDING and status.unfinished() == []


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
