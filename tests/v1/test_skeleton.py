"""v1 skeleton tests. Run: `tests/run-all.sh --noclaude v1_skeleton` (tests/test_v1_skeleton.sh runs this file as a script)."""

import ast
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1 import cli, contracts, events, gh, ontology, stages, status
from tests.v1.fakegh import FakeGH

ITEM = "work.ticket.7"


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"{fn.__name__} did not raise {exc.__name__}")


def test_cli_lists_commands_from_the_folder():
    with tempfile.TemporaryDirectory() as d:
        out = io.StringIO()
        assert cli.main(["--help"], cmd_dir=d, out=out) == 0 and "(none yet)" in out.getvalue()
        (Path(d) / "do_thing.py").write_text("help = 'does a thing'\ndef run(args):\n    print('ran', args)\n    return 3\n")
        (Path(d) / "_private.py").write_text("raise SystemExit('must not load')\n")
        out = io.StringIO()
        cli.main(["--help"], cmd_dir=d, out=out)
        assert "do-thing" in out.getvalue() and "does a thing" in out.getvalue() and "private" not in out.getvalue()
        assert cli.main(["do-thing", "x"], cmd_dir=d) == 3
        assert cli.main(["nope"], cmd_dir=d) == 2


def test_bin_factory_runs():
    r = subprocess.run([str(ROOT / "bin" / "factory"), "--help"], check=False, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("usage: factory"), r.stderr


def fake(items=None):
    f = FakeGH(items)
    gh.use(f)
    return f


def test_set_status_writes_fields_and_one_event():
    with tempfile.TemporaryDirectory() as d:
        ev = Path(d) / "e.jsonl"
        orig, events.path = events.path, lambda: ev
        try:
            f = fake({ITEM: {"Status": "Inbox"}})
            e = status.set_status(ITEM, "Shaping", "value above the shape bar")
            got = f.get_fields(ITEM)
            assert got["Status"] == "Shaping" and got["Code status"] == "Shaping" and got["Since"]
            lines = ev.read_text().splitlines()
            assert len(lines) == 1 and json.loads(lines[0]) == e
            assert (e["from"], e["to"], e["who"], e["item"]) == ("Inbox", "Shaping", "code", ITEM)
            assert set(ontology.EVENT_FIELDS) <= set(e)
            # an item with no Status is New
            f2 = fake({})
            status.set_status("work.idea.1", "Inbox", "filed")
            assert f2.items["work.idea.1"]["Status"] == "Inbox"
        finally:
            events.path = orig


def test_illegal_transition_raises_and_writes_nothing():
    with tempfile.TemporaryDirectory() as d:
        ev = Path(d) / "e.jsonl"
        orig, events.path = events.path, lambda: ev
        try:
            f = fake({ITEM: {"Status": "Inbox"}})
            raises(status.IllegalTransition, status.set_status, ITEM, "Done", "skip ahead")
            raises(ontology.UnknownName, status.set_status, ITEM, "Nowhere", "typo")
            assert f.writes == [] and not ev.exists()
        finally:
            events.path = orig


def test_failed_write_undoes_the_status_change():
    old = {"Status": "Inbox", "Since": "2026-12-01T00:00:00+00:00", "Code status": "Inbox", "Rounds": 1}
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "file").write_text("")
        ev = Path(d) / "e.jsonl"
        orig, events.path = events.path, lambda: Path(d) / "file" / "e.jsonl"  # its folder is a file: the event write fails
        try:
            f = fake({ITEM: old})
            raises(OSError, status.set_status, ITEM, "Shaping", "why")
            assert f.writes[0][1]["Status"] == "Shaping" and f.get_fields(ITEM) == old
            f = fake({})  # a new item goes back to having no Status
            raises(OSError, status.set_status, "work.idea.1", "Inbox", "filed")
            assert len(f.writes) == 2 and not any(f.get_fields("work.idea.1").values())
            # the undo fails too: the event's failure is raised, with a note saying so
            f = fake({ITEM: old})
            write = f.set_fields
            f.set_fields = lambda i, x: write(i, x) if not f.writes else (_ for _ in ()).throw(RuntimeError("GitHub down"))
            e = raises(OSError, status.set_status, ITEM, "Shaping", "why")
            assert "GitHub down" in e.__notes__[0] and "no event" in e.__notes__[0]
            # GitHub fails after writing Status: undone as well, and no event
            events.path = lambda: ev
            f = fake({ITEM: old})
            write = f.set_fields

            def half(i, x):
                write(i, x)
                if len(f.writes) == 1:
                    raise RuntimeError("lost the connection")

            f.set_fields = half
            raises(RuntimeError, status.set_status, ITEM, "Shaping", "why")
            assert f.get_fields(ITEM) == old and not ev.exists()
            # stopped between the two writes (Ctrl-C): undone as well
            events.path = lambda: (_ for _ in ()).throw(KeyboardInterrupt())
            f = fake({ITEM: old})
            raises(KeyboardInterrupt, status.set_status, ITEM, "Shaping", "why")
            assert len(f.writes) == 2 and f.get_fields(ITEM) == old
        finally:
            events.path = orig


def test_events_append_one_line_per_call():
    with tempfile.TemporaryDirectory() as d:
        ev = Path(d) / "e.jsonl"
        events.write(ITEM, "code", "1", "New", "Inbox", "why", file=ev)
        events.write(ITEM, "code", "1", "New", "Inbox", "why", file=ev)
        rows = [json.loads(line) for line in ev.read_text().splitlines()]
        assert len(rows) == 2 and all(set(ontology.EVENT_FIELDS) <= set(r) for r in rows)


def writes_status(root):
    """Files under root, other than status.py, gh/ and contracts.py, that call a field writer (reads of Status are fine).
    contracts.py's write_fields refuses the three Status fields: tests/v1/test_contracts.py proves it."""
    bad = []
    for f in sorted(Path(root).rglob("*.py")):
        rel = f.relative_to(root)
        if str(rel) in ("status.py", "contracts.py") or rel.parts[0] == "gh":
            continue
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Attribute) and node.attr in ("set_fields", "set_field"):
                bad.append(f"{rel}:{node.lineno} calls {node.attr}")
    return bad


def test_only_status_py_writes_status():
    assert writes_status(ROOT / "lib" / "v1") == []
    with tempfile.TemporaryDirectory() as d:  # the scan does catch an offender
        (Path(d) / "gh").mkdir()
        (Path(d) / "gh" / "ok.py").write_text("X = 'Status'\n")
        (Path(d) / "sneaky.py").write_text("def f(c):\n    c.set_fields('i', {'Status': 'Done'})\n")
        assert len(writes_status(d)) == 1


def test_stage_discovery_and_dispatch():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.py").write_text("handles = ['Ready']\ndef run(ctx, item):\n    pass\n")
        (Path(d) / "b.py").write_text("handles = ['Checking', 'CI']\ndef run(ctx, item):\n    pass\n")
        (Path(d) / "_skip.py").write_text("raise SystemExit('must not load')\n")
        found = stages.discover(d)
        assert set(found) == {"a", "b"}
        seen = []
        found["a"].run, found["b"].run = (lambda c, i: seen.append(("a", i))), (lambda c, i: seen.append(("b", i)))
        cards = [contracts.BoardItem(n, {"Status": s, "Code status": s}) for n, s in (("x", "Ready"), ("y", "CI"), ("z", "Done"))]
        ctx = contracts.Ctx(org="lab", cfg={}, core=None, read_board=lambda: cards, host="mac")
        assert stages.dispatch(ctx, found).called == [("a", "x"), ("b", "y")] == seen
        (Path(d) / "c.py").write_text("handles = ['Ready']\ndef run(ctx, item):\n    pass\n")
        raises(ontology.OntologyError, stages.discover, d)
        (Path(d) / "c.py").write_text("handles = ['Madeup']\ndef run(ctx, item):\n    pass\n")
        raises(ontology.UnknownName, stages.discover, d)
    assert isinstance(stages.discover(), dict)  # the real folder: whatever later deliverables add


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
