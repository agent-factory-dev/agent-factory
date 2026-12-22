"""The only code that writes Status. Four calls, each writing the fields and one event:

  set_status(item, to, why)   a move code makes; the ontology's transitions must allow it
  accept_human_move(item)     a human moved the item and human-moves.yaml allows it: the marker follows
  revert(item)                any other human move: Status goes back to the marker
  mirror_close(item)          the issue was closed by a human, or by the merge of its PR: Dropped or Done, from any state

The `Code status` marker is the last value code wrote, kept on GitHub so another machine sees it; Status and marker differ
only when a human moved the item. An illegal move raises and writes nothing.
The write and its event are one step: if either fails, the fields go back to what they were and the failure is raised.
GitHub takes the fields one by one, so a kill can leave a move half-written, which looks like a human's. While a move is being
written, a record of it is kept beside the event log; `unfinished` lists the records left behind and `finish` settles one.
"""

import contextlib
import json
import os
from datetime import UTC, datetime

from lib import lock
from lib.v1 import github
from lib.v1.control import events, ontology

STATUS, SINCE, CODE_STATUS = "Status", "Since", "Code status"
NEW = "New"  # the step before Inbox: an item with no Status yet  # lint: ok the entry step


class IllegalTransition(ontology.OntologyError):
    pass


def set_status(item, to, why, who="code", what=None, tokens=0, cost=0, duration=0, via=None):
    """Move `item` (full name repo.type.id) to `to`. `what` defaults to the transition id.
    `via="Gate"` says the Ready gate ran: it is the only way from Shaping to Ready, and also records a failed gate (Shaping again, or Rethink).
    A move of the item that a kill cut short is finished first; when that was this same move, its event is returned."""
    onto = ontology.default()
    client = github.client()
    done = finish(item)
    if done and done["to"] == to:
        return done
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


def mirror_close(item, merged=False, who="human"):
    """The issue was closed (the caller checked), and Status follows, from any state: Done when its change is merged, else Dropped.
    Returns the event, or None when it already has."""
    onto = ontology.default()
    client = github.client()
    before = client.get_fields(item)
    frm, to = before.get(STATUS) or NEW, onto.human_moves["close"]["mirrored-when-merged" if merged else "mirrored-as"]
    if frm == to == before.get(CODE_STATUS):
        return None
    why = "a person merged its pull request" if merged else "a person closed the issue"
    return _write(client, item, before, {STATUS: to, CODE_STATUS: to, SINCE: _today()}, who, "close", frm, to, why)


def _human_move(item):
    """(ontology, client, fields, the marker's state, the state on the board). A marker that names no state raises."""
    onto = ontology.default()
    client = github.client()
    before = client.get_fields(item)
    marker, now = before.get(CODE_STATUS) or NEW, before.get(STATUS) or NEW
    if marker != NEW:
        onto.state(marker)
    return onto, client, before, marker, now


def _today():
    return datetime.now(UTC).date().isoformat()  # the board's Since is a date; hours come from the event log


def unfinished():
    """The items whose Status a move left half-written: cut short by a kill, or being written by another process now. Not a move from
    a state to itself (a failed gate): the card looks the same, and its stage makes the move again, which finishes it."""
    cuts = [_read(f) for f in sorted(_records().glob("*.json"))]
    return [item for item, _, _, frm, to, *_ in (cut["event"] for cut in cuts if cut) if frm != to]


def finish(item):
    """Settle a move of the item that was cut short, and return its event. When GitHub shows no trace of it, it is dropped (None):
    it never happened, and whoever wanted it asks again. A move that failed, and whose undo failed too, is undone (None): its caller was
    told that it failed. Raises lock.Locked while another process is writing it."""
    record = _record(item)
    if not record.exists():
        return None
    with _alone(item):
        cut = _read(record)
        if cut is None:
            return None
        event = _logged(cut)
        if event is None:
            before, fields, now = cut["before"], cut["fields"], github.client().get_fields(item)
            names = list(fields)  # in the order they are written, so all before the last one there were written too
            if cut["failed"]:
                back = {f: before[f] for f in reversed(names) if now.get(f) == fields[f] != before[f]}
                if back:
                    github.client().set_fields(item, back)
                record.unlink()
                return None
            there = [n for n, f in enumerate(names) if now.get(f) == fields[f] != before[f]]
            if there:
                rest = {f: fields[f] for f in names[there[-1] + 1 :]}
                if rest:
                    github.client().set_fields(item, rest)
                event = events.write(*cut["event"])
        record.unlink()
        return event


def _records():
    """The folder of the records of this org: a Mac may run a loop for each of two, and both have a work repo."""
    return events.path().with_name(f"{events.path().stem}.moving") / github.client().org


def _place(item):
    repo, _, number = item.rsplit(".", 2)  # not the type: an Idea becomes a ticket
    return f"card-{repo}.{number}"


def _record(item):
    return _records() / f"{_place(item)}.json"


def _read(record):
    """What a record says; None when it is gone (its writer finished) or damaged (nobody can tell: the card is judged as it is)."""
    try:
        return json.loads(record.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def _save(record, cut):
    tmp = record.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(cut))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(record)  # whole or not at all


def _alone(item):
    """The lock on the item's moves; the OS frees it when its holder dies."""
    _records().mkdir(parents=True, exist_ok=True)
    return lock.acquire(_records(), _place(item))


def _logged(cut):
    """The move's event, when it was written before the kill."""
    from lib.v1.control.contracts import read_events  # here: contracts imports this module

    found = read_events(events.path(), cut["log_size"])[0]
    return next((e for e in found if [e["item"], *(e.get(f) for f in ontology.EVENT_FIELDS)] == cut["event"]), None)


def _write(client, item, before, fields, who, what, frm, to, why, tokens=0, cost=0, duration=0):
    event = [item, who, what, frm, to, why, tokens, cost, duration]
    log = events.path()
    cut = {
        "event": event,
        "before": {f: before.get(f) for f in fields},
        "fields": fields,
        "log_size": log.stat().st_size if log.exists() else 0,
        "failed": False,
    }
    with _alone(item):
        record = _record(item)
        _save(record, cut)
        try:
            client.set_fields(item, fields)
            done = events.write(*event)
        except BaseException as e:  # Ctrl-C and SystemExit too
            try:  # last field first, so that a kill or a failure in here leaves what `finish` knows. None clears a field that was not set
                client.set_fields(item, {f: before.get(f) for f in reversed(fields)})
            except Exception as undo:  # noqa: BLE001 the first failure is the one to raise
                e.add_note(
                    f"{item}: undoing {frm} -> {to} failed too, so Status may be {to} with no event until the next tick undoes it: {undo!r}"
                )
                with contextlib.suppress(OSError):  # a full disk
                    _save(record, cut | {"failed": True})
            else:
                record.unlink()
            raise
        record.unlink()
        return done
