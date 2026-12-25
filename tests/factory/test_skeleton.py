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
import github
from control import FOLDERS, cli, contracts, events, ontology, pipeline, status
from tests.factory.fakegh import FakeGH

ITEM = "factory-site.ticket.7"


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
    github.use(f)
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
            status.set_status("factory-site.idea.1", "Inbox", "filed")
            assert f2.items["factory-site.idea.1"]["Status"] == "Inbox"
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

    def fails(e):
        def write(*a, **k):
            raise e

        return write

    with tempfile.TemporaryDirectory() as d:
        ev = Path(d) / "e.jsonl"
        orig, events.path = (events.path, events.write), lambda: ev
        events.write = fails(OSError("disk full"))
        try:
            f = fake({ITEM: old})
            raises(OSError, status.set_status, ITEM, "Shaping", "why")
            assert f.writes[0][1]["Status"] == "Shaping" and f.get_fields(ITEM) == old
            f = fake({})  # a new item goes back to having no Status
            raises(OSError, status.set_status, "factory-site.idea.1", "Inbox", "filed")
            assert len(f.writes) == 2 and not any(f.get_fields("factory-site.idea.1").values())
            # the undo fails too: the event's failure is raised, with a note saying so
            f = fake({ITEM: old})
            write = f.set_fields
            f.set_fields = lambda i, x: write(i, x) if not f.writes else (_ for _ in ()).throw(RuntimeError("GitHub down"))
            e = raises(OSError, status.set_status, ITEM, "Shaping", "why")
            assert "GitHub down" in e.__notes__[0] and "no event" in e.__notes__[0]
            # it is undone once GitHub works again
            f.set_fields, events.write = write, orig[1]
            assert status.unfinished() == [ITEM] and status.finish(ITEM) is None
            assert f.get_fields(ITEM) == old and status.unfinished() == [] and not ev.exists()
            # GitHub fails after writing Status: undone as well, and no event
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
            events.write = fails(KeyboardInterrupt())
            f = fake({ITEM: old})
            raises(KeyboardInterrupt, status.set_status, ITEM, "Shaping", "why")
            assert len(f.writes) == 2 and f.get_fields(ITEM) == old and status.unfinished() == []
        finally:
            events.path, events.write = orig


def test_events_append_one_line_per_call():
    with tempfile.TemporaryDirectory() as d:
        ev = Path(d) / "e.jsonl"
        events.write(ITEM, "code", "1", "New", "Inbox", "why", file=ev)
        events.write(ITEM, "code", "1", "New", "Inbox", "why", file=ev)
        rows = [json.loads(line) for line in ev.read_text().splitlines()]
        assert len(rows) == 2 and all(set(ontology.EVENT_FIELDS) <= set(r) for r in rows)


GUARDED = {"Status", "Since", "Code status"}
WRITERS = ("set_fields", "set_field", "set_item_value", "clear_item_value")


def writes_status(root, files=None):
    """Lines under root (or in `files` under it) that could write Status outside status.py. In github/ (the generic writers) only the field's name is an offence;
    elsewhere any writer call is, unless its fields are a literal dict that names no guarded field (a stage may write Rounds or Worker).
    contracts.py is left out: its write_fields refuses the three guarded fields, which tests/factory/test_contracts.py proves."""
    bad = []
    for f in sorted(files or Path(root).rglob("*.py")):
        rel = f.relative_to(root)
        if str(rel) in ("control/status.py", "control/contracts.py"):
            continue
        for node in ast.walk(ast.parse(f.read_text())):
            if rel.parts[0] == "github":
                if isinstance(node, ast.Constant) and node.value in ("Status", "Code status"):
                    bad.append(f"{rel}:{node.lineno} names {node.value}")
            elif isinstance(node, ast.ImportFrom) and {a.name for a in node.names} & set(WRITERS):
                bad.append(f"{rel}:{node.lineno} imports a field writer")
            elif isinstance(node, ast.Attribute) and node.attr in WRITERS:
                bad.append(f"{rel}:{node.lineno} uses {node.attr}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "set_fields":
                arg = node.args[1] if len(node.args) == 2 else None
                keys = [getattr(k, "value", None) for k in arg.keys] if isinstance(arg, ast.Dict) else [None]
                if all(isinstance(k, str) and k not in GUARDED for k in keys):
                    node.func.attr = "ok"  # ast.walk goes outside in: the attribute inside this call comes later
    return bad


def test_only_status_py_writes_status():
    code = [f for name in FOLDERS for f in (ROOT / name).rglob("*.py")]
    assert ROOT / "control" / "status.py" in code and writes_status(ROOT, code) == []
    offenders = {
        "sneaky.py": "def f(c):\n    c.set_fields('i', {'Status': 'Done'})\n",
        "marker.py": "def f(c):\n    c.set_fields('i', {'Rounds': 1, 'Code status': 'Done'})\n",
        "hidden.py": "def f(c, x):\n    c.set_fields('i', x)\n",
        "alias.py": "def f(c):\n    w = c.set_fields\n    w('i', {'Status': 'Done'})\n",
        "direct.py": "def f(fields, c):\n    fields.set_item_value(c, 'p', 'i', {}, 'Done')\n",
        "imported.py": "from github.fields import set_item_value as w\n",
        "stages/status.py": "def f(c):\n    c.set_fields('i', {'Status': 'Done'})\n",
        "github/bad.py": "X = 'Status'\n",
    }
    fine = {
        "github/ok.py": "def f(c, x):\n    c.set_fields('i', x)\n",
        "rounds.py": "def f(c):\n    c.set_fields('i', {'Rounds': 2})\n    return c.get_fields('i')['Status']\n",
    }
    with tempfile.TemporaryDirectory() as d:  # the scan does catch an offender
        for name, text in {**offenders, **fine}.items():
            (Path(d) / name).parent.mkdir(exist_ok=True)
            (Path(d) / name).write_text(text)
        assert sorted(line.split(":")[0] for line in writes_status(d)) == sorted(offenders)


def test_stage_discovery_and_dispatch():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.py").write_text("handles = ['Ready']\ndef run(ctx, item):\n    pass\n")
        (Path(d) / "b.py").write_text("handles = ['Checking', 'CI']\ndef run(ctx, item):\n    pass\n")
        (Path(d) / "_skip.py").write_text("raise SystemExit('must not load')\n")
        found = pipeline.discover(d)
        assert set(found) == {"a", "b"}
        seen = []
        found["a"].run, found["b"].run = (lambda c, i: seen.append(("a", i))), (lambda c, i: seen.append(("b", i)))
        cards = [contracts.BoardItem(n, {"Status": s, "Code status": s}) for n, s in (("x", "Ready"), ("y", "CI"), ("z", "Done"))]
        ctx = contracts.Ctx(org="lab", cfg={}, core=None, read_board=lambda: cards, host="mac")
        assert pipeline.dispatch(ctx, found).called == [("a", "x"), ("b", "y")] == seen
        (Path(d) / "c.py").write_text("handles = ['Ready']\ndef run(ctx, item):\n    pass\n")
        raises(ontology.OntologyError, pipeline.discover, d)
        (Path(d) / "c.py").write_text("handles = ['Madeup']\ndef run(ctx, item):\n    pass\n")
        raises(ontology.UnknownName, pipeline.discover, d)
    assert isinstance(pipeline.discover(), dict)  # the real folder: whatever later deliverables add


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
