"""Human card moves (lib/v1/stages/moves.py): allowed ones kept, the rest put back with a comment, a close mirrored as Dropped.
Run: `tests/run-all.sh --noclaude v1_moves` (tests/test_v1_moves.sh runs this file)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1 import contracts, ontology, runner, stages
from lib.v1.contracts import BLOCK_REASON, PRIORITY, ROUNDS, STATE, WORKER
from lib.v1.gh import issues, pulls
from tests.v1.stubs import CLAIMED, STAGES, WORK, World

ONTO = ontology.default()
FOUND = {"moves": stages.discover()["moves"]}
ENDS = [s for s, d in ONTO.states.items() if d.get("terminal")]
LIVE = [s for s in ONTO.states if s not in ENDS]
ROWS = {t["id"]: t for t in ONTO.transitions}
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
        "Moved back to Building: a person cannot move a card from Building to Done. Allowed here: close the issue as not planned."
    )
    assert "move it to Backlog, or move it to Parked, or close" in ready
    assert "merge the PR" in merge and "end state" in done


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
        assert (w.status(new), marker(w, new)) == (None, None) and "cleared" in said(w, new)[0]
        assert w.status(cleared) == STATE.BUILDING and "no Status" in said(w, cleared)[0]
        assert w.gh.items[untouched] == {} and said(w, untouched) == []


def test_closed_as_not_planned_is_dropped_from_any_live_state():
    for state in LIVE:
        with World() as w:
            w.runner.hold = True
            item = w.put(state)
            session = (w.claim(item) or {}).get("session")
            log = moves(w)
            close(w, item)
            tick(w)
            tick(w)
            assert w.status(item) == marker(w, item) == STATE.DROPPED and said(w, item) == [], state
            assert moves(w)[len(log) :] == [("human", "close", state, STATE.DROPPED)]
            assert w.runner.stopped == ([session["workdir"]] if session else [])
            assert not w.gh.items[item].get(WORKER) and not w.fields(item).get(BLOCK_REASON)
            if state in CLAIMED:
                claim = w.claim(item)
                assert claim["outcome"] and claim["session"] is None and claim["branch"]


def test_a_close_wins_over_a_drag_and_other_closes_are_not_mirrored():
    with World() as w:
        dragged, done, dup = (w.put(STATE.BUILDING) for _ in range(3))
        w.drag(dragged, STATE.DONE)
        close(w, dragged)
        close(w, done, "completed")  # what a merged PR does before code writes Done
        close(w, dup, "duplicate")
        dropped = w.put(STATE.DROPPED)
        w.drag(dropped, STATE.INBOX)  # an old close is no reason to skip the comment
        tick(w)
        assert w.status(dragged) == marker(w, dragged) == STATE.DROPPED and said(w, dragged) == []
        assert moves(w)[:2] == [("code", "revert", STATE.DONE, STATE.BUILDING), ("human", "close", STATE.BUILDING, STATE.DROPPED)]
        assert "closed" in w.events()[0]["why"]
        assert w.status(done) == w.status(dup) == STATE.BUILDING
        assert w.status(dropped) == STATE.DROPPED and len(said(w, dropped)) == 1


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
        there = lambda: stages.tick(w.ctx(host="other"), FOUND)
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
    for w, item in killed_at_each_write(STATE.BUILDING, close):
        assert w.status(item) == marker(w, item) == STATE.DROPPED
        assert w.claim(item)["outcome"] and not w.gh.items[item].get(WORKER) and len(w.runner.stopped) >= 1
    for w, item in killed_at_each_write(STATE.BLOCKED, lambda w, item: w.drag(item, STATE.READY)):
        assert w.status(item) == marker(w, item) == STATE.READY
        assert not w.fields(item).get(BLOCK_REASON) and said(w, item) == []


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
