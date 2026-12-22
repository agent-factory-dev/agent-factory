"""The only code that writes Status. Four calls, each writing the fields and one event:

  set_status(item, to, why)   a move code makes; the ontology's transitions must allow it
  accept_human_move(item)     a human moved the item and human-moves.yaml allows it: the marker follows
  revert(item)                any other human move: Status goes back to the marker
  mirror_close(item)          a human closed the issue as not planned: Dropped, from any state

The `Code status` marker is the last value code wrote, kept on GitHub so another machine sees it; Status and marker differ
only when a human moved the item. An illegal move raises and writes nothing.
The write and its event are one step: if either fails, the fields go back to what they were and the failure is raised.
"""

from datetime import UTC, datetime

from lib.v1 import events, gh, ontology

STATUS, SINCE, CODE_STATUS = "Status", "Since", "Code status"
NEW = "New"  # the step before Inbox: an item with no Status yet  # lint: ok the entry step


class IllegalTransition(ontology.OntologyError):
    pass


def set_status(item, to, why, who="code", what=None, tokens=0, cost=0, duration=0, via=None):
    """Move `item` (full name repo.type.id) to `to`. `what` defaults to the transition id.
    `via="Gate"` says the Ready gate ran: it is the only way from Shaping to Ready, and also records a failed gate (Shaping again, or Rethink)."""
    onto = ontology.default()
    client = gh.client()
    before = client.get_fields(item)
    frm = before.get(STATUS) or NEW
    onto.state(to)
    row = onto.move(frm, to, "code", via)
    if row is None:
        through = f" via {via}" if via else ""
        raise IllegalTransition(f"{item}: {frm} -> {to}{through} is not a transition code may make")
    fields = {STATUS: to, CODE_STATUS: to, SINCE: _today()}
    return _write(client, item, before, fields, who, what or row["id"], frm, to, why, tokens, cost, duration)


def accept_human_move(item, why="allowed human move", who="human"):
    """Keep the human's move: the marker takes the Status. Returns the event, or None when nothing was moved."""
    onto, client, before, frm, to = _human_move(item)
    if frm == to:
        return None
    row = onto.move(frm, to, "human")
    if row is None:
        raise IllegalTransition(f"{item}: {frm} -> {to} is not a move a human may make")
    return _write(client, item, before, {CODE_STATUS: to, SINCE: _today()}, who, row["id"], frm, to, why)


def revert(item, why="not a move a human may make", who="code"):
    """Put Status back to the marker, whatever the two are. Since stays: code's own last change still stands.
    Returns the event, or None when nothing was moved."""
    onto, client, before, back, moved = _human_move(item)
    if back == moved:
        return None
    return _write(client, item, before, {STATUS: before.get(CODE_STATUS)}, who, onto.invalid_move["action"], moved, back, why)


def mirror_close(item, why="a human closed the issue as not planned", who="human"):
    """The issue was closed as not planned (the caller checked): Status follows, from any state.
    Returns the event, or None when it already has."""
    onto = ontology.default()
    client = gh.client()
    before = client.get_fields(item)
    frm, to = before.get(STATUS) or NEW, onto.human_moves["close"]["mirrored-as"]
    if frm == to == before.get(CODE_STATUS):
        return None
    return _write(client, item, before, {STATUS: to, CODE_STATUS: to, SINCE: _today()}, who, "close", frm, to, why)


def _human_move(item):
    """(ontology, client, fields, the marker's state, the state on the board). A marker that names no state raises."""
    onto = ontology.default()
    client = gh.client()
    before = client.get_fields(item)
    marker, now = before.get(CODE_STATUS) or NEW, before.get(STATUS) or NEW
    if marker != NEW:
        onto.state(marker)
    return onto, client, before, marker, now


def _today():
    return datetime.now(UTC).date().isoformat()  # the board's Since is a date; hours come from the event log


def _write(client, item, before, fields, who, what, frm, to, why, tokens=0, cost=0, duration=0):
    try:
        client.set_fields(item, fields)
        return events.write(item, who, what, frm, to, why, tokens, cost, duration)
    except BaseException as e:  # Ctrl-C and SystemExit too
        try:
            client.set_fields(item, {f: before.get(f) for f in fields})  # None clears a field that was not set
        except Exception as undo:  # noqa: BLE001 the first failure is the one to raise
            e.add_note(f"{item}: undoing {frm} -> {to} failed too, so Status may be {to} with no event: {undo!r}")
        raise
