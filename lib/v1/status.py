"""set_status(): the only way code writes Status.

It checks the move against the ontology, writes Status, Since and the `Code status` marker (the last value code wrote,
kept on GitHub so another machine sees it), and writes one event. An illegal move raises and writes nothing.
The write and its event are one step: if either fails, the three fields go back to what they were and the failure is raised.
"""

from datetime import UTC, datetime

from lib.v1 import events, gh, ontology

STATUS, SINCE, CODE_STATUS = "Status", "Since", "Code status"
NEW = "New"  # the step before Inbox: an item with no Status yet  # lint: ok the entry step


class IllegalTransition(ontology.OntologyError):
    pass


def set_status(item, to, why, who="code", what=None, tokens=0, cost=0, duration=0):
    """Move `item` (full name repo.type.id) to `to`. `what` defaults to the transition id."""
    onto = ontology.default()
    client = gh.client()
    before = client.get_fields(item)
    frm = before.get(STATUS) or NEW
    onto.state(to)
    if not onto.allowed(frm, to, "code"):
        raise IllegalTransition(f"{item}: {frm} -> {to} is not a transition code may make")
    if what is None:
        what = next(t["id"] for t in onto.transitions if (t["from"], t["to"], t["mover"]) == (frm, to, "code"))
    now = datetime.now(UTC).isoformat(timespec="seconds")
    fields = {STATUS: to, SINCE: now, CODE_STATUS: to}
    try:
        client.set_fields(item, fields)
        return events.write(item, who, what, frm, to, why, tokens, cost, duration)
    except BaseException as e:  # Ctrl-C and SystemExit too
        try:
            client.set_fields(item, {f: before.get(f) for f in fields})  # None clears a field that was not set
        except Exception as undo:  # noqa: BLE001 the first failure is the one to raise
            e.add_note(f"{item}: undoing {frm} -> {to} failed too, so Status may be {to} with no event: {undo!r}")
        raise
