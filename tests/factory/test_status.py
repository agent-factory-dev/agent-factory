"""Status moves: the gate, human moves, closes, usage limits. Each `both` test runs twice: on the in-memory fake, and on the real
client (github/client.py) over the fake GitHub server. Run: `tests/run-all.sh --noclaude status`."""

import contextlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
import github
from control import events, ontology, status
from github import core as ghcore
from github import fields, issues, projects
from tests.factory.fakegh import FakeGH
from tests.factory.fakegh import core as fake

ITEM = "factory-site.ticket.1"
ONTO = ontology.default()


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"{fn.__name__}{a} did not raise {exc.__name__}")


def real(start):
    """The real client on a fake server: a board as the board build makes it, holding one issue with the fields `start`."""
    core, server, _, _ = fake.make_core(min_mutation_spacing_s=0)
    pid = projects.create(core, "lab", "Factory Site")["id"]
    st = next(f for f in fields.list_project_fields(core, pid) if f["name"] == "Status")
    fields.set_options(core, pid, st["id"], list(ONTO.states))
    for name, kind in (("Since", "DATE"), ("Code status", "TEXT"), ("Rounds", "NUMBER")):
        fields.create_project_field(core, pid, name, kind)
    issues.create(core, "lab/factory-site", "t", "b")
    client = github.connect(core, "lab", "Factory Site")
    client.server, client.pid = server, pid
    if start:
        client.set_fields(ITEM, start)
    return client


def in_memory(start):
    client = FakeGH({ITEM: start} if start else {})
    github.use(client)
    return client


@contextlib.contextmanager
def event_log():
    with tempfile.TemporaryDirectory() as d:
        f, orig = Path(d) / "e.jsonl", events.path
        events.path = lambda: f
        try:
            yield lambda: [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []
        finally:
            events.path = orig


def both(test):
    def run():
        for board in (in_memory, real):
            with event_log() as log:
                try:
                    test(board, log)
                except Exception as e:
                    e.add_note(f"on {board.__name__}")
                    raise

    run.__name__ = test.__name__
    return run


def at(state, marker=None, **more):
    return {"Status": state, "Code status": marker or state, "Since": "2026-12-01", **more}


def pair(client):
    got = client.get_fields(ITEM)
    return got.get("Status"), got.get("Code status")


@both
def test_gate_takes_a_shaped_item_to_ready(board, log):
    c = board(at("Shaping"))
    raises(status.IllegalTransition, status.set_status, ITEM, "Ready", "skipping the gate")
    raises(ontology.UnknownName, status.set_status, ITEM, "Gate", "not a Status")
    raises(ontology.UnknownName, status.set_status, ITEM, "Ready", "why", via="Door")
    assert pair(c) == ("Shaping", "Shaping") and log() == []
    status.set_status(ITEM, "Shaping", "gate failed once", via="Gate")
    assert pair(c) == ("Shaping", "Shaping")
    status.set_status(ITEM, "Ready", "gate checks pass", via="Gate")
    assert pair(c) == ("Ready", "Ready")
    assert [(e["what"], e["from"], e["to"]) for e in log()] == [("17", "Shaping", "Shaping"), ("16", "Shaping", "Ready")]
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", c.get_fields(ITEM)["Since"]) and c.get_fields(ITEM)["Since"] != "2026-12-01"


@both
def test_gate_failed_twice_goes_to_rethink_and_only_shaping_has_a_gate(board, log):
    c = board(at("Shaping"))
    status.set_status(ITEM, "Rethink", "gate failed twice", via="Gate")
    assert pair(c) == ("Rethink", "Rethink") and [e["what"] for e in log()] == ["18"]
    for state in ("Backlog", "Inbox", "Building"):
        c = board(at(state))
        raises(status.IllegalTransition, status.set_status, ITEM, "Ready", "why", via="Gate")
        assert pair(c) == (state, state)
    assert len(log()) == 1


@both
def test_split_child_is_filed_into_shaping_and_passes_the_gate(board, log):
    c = board({})
    status.set_status(ITEM, "Shaping", "split child")
    status.set_status(ITEM, "Ready", "gate checks pass", via="Gate")
    assert pair(c) == ("Ready", "Ready") and [(e["what"], e["from"]) for e in log()] == [("15b", "New"), ("16", "Shaping")]


@both
def test_revert_puts_back_the_marker_after_any_disallowed_move(board, log):
    # (what code wrote, where the human dragged it): none of these is a row in the transitions table
    moves = [
        ("Done", "Building"),
        ("Building", "Done"),
        ("Checking", "Ready"),
        ("Ready", "Merging"),
        ("Merged", "Inbox"),
        ("Shaping", "Ready"),
    ]
    for n, (code, human) in enumerate(moves, 1):
        assert not ONTO.allowed(code, human)
        c = board(at(human, marker=code, Rounds=2))
        raises(status.IllegalTransition, status.accept_human_move, ITEM)
        assert pair(c) == (human, code)
        e = status.revert(ITEM)
        assert c.get_fields(ITEM) == at(code, Rounds=2)  # Since is still code's own last change
        assert (e["what"], e["who"], e["from"], e["to"]) == ("revert", "code", human, code) and len(log()) == n
        assert status.revert(ITEM) is None and len(log()) == n  # nothing left to undo


@both
def test_revert_a_status_set_or_cleared_by_hand(board, log):
    c = board({"Status": "Ready"})  # code never wrote this item: it goes back to having no Status
    raises(status.IllegalTransition, status.accept_human_move, ITEM)
    assert status.revert(ITEM)["to"] == "New" and pair(c) == (None, None)
    c = board({"Code status": "Building"})  # a human cleared Status
    raises(status.IllegalTransition, status.accept_human_move, ITEM)
    assert status.revert(ITEM)["from"] == "New" and pair(c) == ("Building", "Building")
    c = board({"Status": "Ready", "Code status": "Nowhere"})  # a marker that is no state is an error, not a value to write
    raises(ontology.UnknownName, status.revert, ITEM)
    assert pair(c) == ("Ready", "Nowhere") and len(log()) == 2


@both
def test_accept_updates_the_marker_for_every_allowed_human_move(board, log):
    rows = {t["id"]: t for t in ONTO.transitions if t["mover"] == "human"}
    listed = [str(i) for m in ONTO.human_moves.values() for i in m["transitions"] if str(i) in rows]
    assert sorted(listed) == sorted(rows)  # every human row is a listed human move
    for n, row in enumerate(rows.values(), 1):
        c = board(at(row["to"], marker=row["from"]))
        e = status.accept_human_move(ITEM)
        assert pair(c) == (row["to"], row["to"]) and c.get_fields(ITEM)["Since"] != "2026-12-01"
        assert (e["what"], e["who"], e["from"], e["to"]) == (row["id"], "human", row["from"], row["to"]) and len(log()) == n
        assert status.accept_human_move(ITEM) is None and len(log()) == n


@both
def test_a_close_is_dropped_from_any_state(board, log):
    n = 0
    for state in ONTO.states:
        c = board(at(state))
        e = status.mirror_close(ITEM)
        if state == "Dropped":
            assert e is None
            continue
        n += 1
        assert pair(c) == ("Dropped", "Dropped") and (e["what"], e["who"], e["from"], e["to"]) == ("close", "human", state, "Dropped")
        assert status.mirror_close(ITEM) is None and len(log()) == n
    board(at("Blocked"))
    e = status.mirror_close(ITEM, merged=True)
    assert (e["what"], e["who"], e["from"], e["to"]) == ("close", "human", "Blocked", "Done") and len(log()) == n + 1
    c = board(at("Dropped", marker="Building"))  # dragged to Dropped by hand and closed: the marker follows
    status.mirror_close(ITEM)
    assert pair(c) == ("Dropped", "Dropped") and len(log()) == n + 2


@both
def test_ordinary_illegal_code_moves_are_refused(board, log):
    for frm, to in [
        ("Building", "Dropped"),
        ("Done", "Building"),
        ("Building", "Done"),
        ("Inbox", "Ready"),
        ("Backlog", "Ready"),
        ("Ready", "Ready"),
    ]:
        c = board(at(frm))
        raises(status.IllegalTransition, status.set_status, ITEM, to, "why")
        assert pair(c) == (frm, frm)
    for row in ONTO.transitions:  # a human's move is not code's, unless code has a row of its own
        if row["mover"] == "human" and not ONTO.allowed(row["from"], row["to"], "code"):
            board(at(row["from"]))
            raises(status.IllegalTransition, status.set_status, ITEM, row["to"], "why")
    assert log() == []


@both
def test_a_failed_event_undoes_each_kind_of_write(board, log):
    def broken():
        raise OSError("disk full")

    calls = [
        (at("Building", marker="Done"), status.revert),
        (at("Ready", marker="Blocked"), status.accept_human_move),
        (at("Building"), status.mirror_close),
        ({}, lambda item: status.set_status(item, "Inbox", "filed")),
    ]
    events.path, orig = broken, events.path
    try:
        for start, call in calls:
            c = board(start)
            raises(OSError, call, ITEM)
            assert {k: v for k, v in c.get_fields(ITEM).items() if v is not None} == start
    finally:
        events.path = orig
    assert log() == []


def test_a_usage_limit_has_an_outcome_in_every_state_that_runs_a_session():
    assert set(ONTO.usage_limits) == {"Inbox", "Shaping", "Building", "Checking", "Sent back"}
    for state in ("Inbox", "Shaping"):  # Status stays: from Blocked the way out is Ready, which would skip triage and the gate
        assert ONTO.usage_limit(state)["outcome"] == "wait" and not ONTO.allowed(state, "Blocked")
    for state in ("Building", "Checking", "Sent back"):
        u = ONTO.usage_limit(state)
        assert (u["outcome"], u["reason"]) == ("block", "outside-down") and ONTO.allowed(state, "Blocked", "code")
    raises(ontology.UnknownName, ONTO.usage_limit, "Merging")


def test_client_is_the_real_one_and_the_module_does_not_hide_the_function():
    from github.client import Client

    c = real({})
    assert callable(github.client) and github.client() is c and type(c) is Client
    github.use(None)
    assert "connect" in str(raises(RuntimeError, github.client))


def test_real_client_reads_writes_and_clears_every_kind_of_field():
    c = real({})
    assert c.get_fields(ITEM) == {} and c.server.projects[c.pid]["items"] == {}  # reading does not add the issue to the board
    c.set_fields(ITEM, at("Ready", Rounds=0))
    assert c.get_fields(ITEM) == at("Ready", Rounds=0)
    c.set_fields(ITEM, {"Since": None, "Rounds": None, "Status": "Taken"})
    assert c.get_fields(ITEM) == {"Status": "Taken", "Code status": "Ready"}
    assert len(c.server.projects[c.pid]["items"]) == 1
    raises(ValueError, c.set_fields, ITEM, {"Status": "Ready", "Nope": 1})
    raises(ValueError, c.set_fields, ITEM, {"Rounds": 1, "Status": "Nowhere"})
    raises(ghcore.GHError, c.get_fields, "factory-site.ticket.99")
    assert c.get_fields(ITEM) == {"Status": "Taken", "Code status": "Ready"}  # refused before the first write
    raises(LookupError, github.connect(c.core, "lab", "Nope").get_fields, ITEM)


def test_real_client_finds_the_item_among_several_projects():
    c = real(at("Ready"))
    c.server.page_size = 1
    node = c.server.issues[("lab/factory-site", 1)]["node_id"]
    for i in range(2):  # the same issue on other projects: other items, other fields
        projects.add_item(c.core, projects.create(c.core, "lab", f"P{i}")["id"], node)
    late = github.connect(c.core, "lab", "P1")
    assert late.get_fields(ITEM) == {} and late._locate(ITEM)["id"] and c.get_fields(ITEM) == at("Ready")
    issues.create(c.core, "lab/my.repo", "t", "b")  # a repo name with a dot
    c.set_fields("my.repo.ticket.1", {"Status": "Inbox"})
    assert c.get_fields("my.repo.ticket.1") == {"Status": "Inbox"} and c.get_fields(ITEM)["Status"] == "Ready"


def test_real_client_skips_a_closed_project_with_the_same_title():
    c = real(at("Ready"))
    c.server.projects[c.pid]["closed"] = True
    raises(LookupError, github.connect(c.core, "lab", "Factory Site").get_fields, ITEM)
    new = projects.create(c.core, "lab", "Factory Site")["id"]
    again = github.connect(c.core, "lab", "Factory Site")
    assert again.get_fields(ITEM) == {} and again._project()["id"] == new


def test_real_client_a_write_github_refuses_halfway_is_undone():
    with event_log() as log:
        c = real(at("Inbox"))
        write, calls = fields.set_item_value, []

        def flaky(*a):
            calls.append(a)
            if len(calls) == 2:
                raise ghcore.GHError(500, "boom")
            return write(*a)

        fields.set_item_value = flaky
        try:
            raises(ghcore.GHError, status.set_status, ITEM, "Shaping", "why")
        finally:
            fields.set_item_value = write
        assert c.get_fields(ITEM) == at("Inbox") and log() == []


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                bad = 1
                print(f"FAIL {name}: {type(e).__name__}: {e} {getattr(e, '__notes__', '')}")
    sys.exit(bad)
