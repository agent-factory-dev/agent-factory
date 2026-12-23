"""Human card moves: works no state. Before any stage acts, `on_tick(ctx)` finishes the factory's own moves that a kill cut short, which
look like a person's (control/status.py), then settles each card a person touched since the last tick:

  the issue was closed                          its session is stopped, its claim ended, and Status follows: Dropped, or Done when
                                                its PR is merged
  Status changed, and human-moves.yaml has it   kept: the marker follows
  Status changed in any other way               put back, with a one-line comment saying why

What a person may do is read from core/ontology-v1/human-moves.yaml. The Status writes and their events are in control/status.py.
"""

from control import contracts, events, status
from control.contracts import BLOCK_REASON, STATE
from delivery import runner
from github import issues, pulls
from github.core import GHError
from lib import lock

when_paused = True  # only to finish cut moves


def on_tick(ctx):
    failed, half_moved = _finish_cut_moves()
    for card in [] if ctx.cfg["paused"] else list(ctx.board()):
        if contracts.key(card.name) in half_moved:
            continue
        try:
            _settle(ctx, card)
        except Exception as e:  # noqa: BLE001 one bad card must not leave the others unsettled
            e.add_note(card.name)
            failed.append((card.name, e))
    if failed:
        raise ExceptionGroup("; ".join(f"{name}: {e!r}" for name, e in failed), [e for _, e in failed])


def _finish_cut_moves():
    """([(item, exception)], the keys of the cards whose move is still half-written)"""
    failed, half_moved = [], set()
    for name in status.unfinished():
        try:
            status.finish(name)
        except Exception as e:  # noqa: BLE001 its card waits for the next tick
            half_moved.add(contracts.key(name))
            if not isinstance(e, lock.Locked):  # locked: another process is writing it now
                e.add_note(name)
                failed.append((name, e))
    return failed, half_moved


def _settle(ctx, card):
    if card.human_moved:  # the board may have been read minutes ago: judge what is there now
        card = contracts.BoardItem(card.name, ctx.gh.get_fields(card.name))
    marker, now = card.fields.get(status.CODE_STATUS) or status.NEW, card.status or status.NEW
    if marker == now == status.NEW:
        return  # code never gave this card a Status, and neither did a person
    if not _is_end(ctx, marker) and (end := _end_of_closed(ctx, card.name, marker)):
        merged = end == STATE.DONE
        _let_go(ctx, card.name, marker, "a person merged its pull request" if merged else "a person closed the issue")
        if card.human_moved:
            status.revert(card.name, "dragged, then closed: only the close counts")  # so the log says which state it really left
        status.mirror_close(card.name, merged)
    elif not card.human_moved:
        return
    elif _allowed(ctx, marker, now):
        _let_go(ctx, card.name, marker, f"a person moved it to {now}")  # triage may be scoring an Inbox item
        if (marker, now) == (STATE.BLOCKED, STATE.READY):
            _stop_waiting(ctx, card.name)  # first: killed after the move is kept, nothing would come back here
        status.accept_human_move(card.name)
    else:
        said = _say(ctx, card.name, _why(ctx, marker, now))  # first: killed after the undo, nobody would know why it went back
        status.revert(card.name, _undo_reason(said))


def _is_end(ctx, state):
    return ctx.onto.states.get(state, {}).get("terminal", False)


def _end_of_closed(ctx, item, state):
    """Where the card of a closed issue goes, or None when a stage moves it. The merge stage and the "Closes" line of a merged PR close
    the issue too, before the card is Done. The issue is read before the PR, so a merge in between is seen."""
    issue = issues.get(ctx.core, *ctx.issue(item))
    if issue["state"] != "closed":
        return None
    by_hand = issue["state_reason"] == "not_planned"  # only a person gives this reason: a merge closes as completed
    if _merged(ctx, item, by_hand):
        # these three stages see the merge themselves; the others would go on with work that is merged already
        return None if state in (STATE.CI, STATE.MERGING, STATE.YOUR_MERGE) else STATE.DONE
    if not by_hand and not _on_the_line(ctx, state):
        return None  # triage closes duplicates itself, and /rethink may open a closed item again (ideas/stages/)
    if state == STATE.READY and contracts.split_is_done(ctx, item):
        return None
    return STATE.DROPPED


def _on_the_line(ctx, state):
    """From Ready on it is a ticket that gets built; before that it is an Idea."""
    return state == STATE.READY or ctx.onto.states.get(state, {}).get("side") == "factory"


def _merged(ctx, item, by_hand):
    """Is the item's PR merged? One that is gone, with its repo, say, is not; nor, when a person closed the issue `by_hand`, is one that
    GitHub does not show now: they can always give a ticket up."""
    claim = contracts.read_claim(ctx, item)[1]
    if not claim or not claim["pr"]:
        return False
    try:
        return pulls.get(ctx.core, *contracts.parse_ref(claim["pr"]))["merged"]
    except GHError as e:
        if by_hand or e.status in contracts.GONE:
            return False
        raise


def _rows(ctx, frm):
    """[(human move, its transition row)] for the listed moves that start in `frm`."""
    by_id = {t["id"]: t for t in ctx.onto.transitions}
    rows = [(mv, by_id[str(i)]) for mv in ctx.onto.human_moves.values() for i in mv["transitions"]]
    return [(mv, row) for mv, row in rows if row["from"] == frm]


def _by_drag(row):
    """Is it a card drag? Else the person acts elsewhere (merges the PR) and code moves the card."""
    return row["mover"] == "human"


def _allowed(ctx, frm, to):
    return any(row["to"] == to and _by_drag(row) for _, row in _rows(ctx, frm))


def _let_go(ctx, item, state, outcome):
    """The item leaves `state` for good: clear its Block reason, stop its session and end its claim, when it has them. Refused
    while another worker's lease lasts: tried again next tick."""
    if state == STATE.BLOCKED:
        ctx.write_fields(item, {BLOCK_REASON: None})
    claim = contracts.read_claim(ctx, item)[1]
    if claim is None or claim["outcome"]:
        return
    if claim["session"]:
        runner.stop_session(ctx, claim["session"])
    contracts.end(ctx, item, outcome)


def _stop_waiting(ctx, item):
    """A person says the ticket is ready: the wait after its last failure is over. A usage limit's reset is not a person's to end."""
    claim = contracts.read_claim(ctx, item)[1]
    if claim and claim["retry_at"] and claim["error"] != contracts.USAGE_LIMIT:
        contracts.update_claim(ctx, item, retry_at=None)


def _why(ctx, frm, to):
    """One line: what was undone, and what a person may do from here."""
    if frm == status.NEW:
        return (
            f"The factory took this card out of {to} again. It works only on ideas that were given to it, not on cards that a person "
            "adds to the board. To have it build this, give it the idea with `/braindump` in Claude Code."
        )
    undone = f"The factory moved this card back to {frm}, because a card cannot go from {frm} to {to if to != status.NEW else 'no Status'} by hand."
    if _is_end(ctx, frm):
        return f"{undone} {frm} is final: nothing more happens to this ticket. {contracts.NOTHING}"
    ways = [f"move it to {row['to']}" if _by_drag(row) else _first_words(mv) for mv, row in _rows(ctx, frm)]
    ways += [_first_words(mv) for mv in ctx.onto.human_moves.values() if "mirrored-as" in mv]
    return f"{undone} What you can do from here: {', or '.join(ways)}."


def _first_words(move):
    text = move["meaning"].partition(";")[0]
    return text[0].lower() + text[1:]


def _say(ctx, item, text):
    """Comment, and return the comment's id. One that a kill or a failed write left without its undo is used, not repeated."""
    repo, number = ctx.issue(item)
    said = issues.comments(ctx.core, repo, number)
    if said and said[-1]["body"] == text and not _was_undone(item, said[-1]["id"]):
        return said[-1]["id"]
    return issues.comment(ctx.core, repo, number, text)["id"]


def _undo_reason(comment_id):
    return f"not a move a human may make; comment {comment_id}"


def _was_undone(item, comment_id):
    return any(
        e.get("what") == contracts.REVERT and e.get("why") == _undo_reason(comment_id) and contracts.key(e["item"]) == contracts.key(item)
        for e in contracts.read_events(events.path())[0]
        if contracts.about_item(e)
    )
