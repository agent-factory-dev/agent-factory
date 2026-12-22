"""The six folders of lib/v1/, and what the core may import. Run: `tests/run-all.sh --noclaude v1_layout`."""

import ast
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
V1 = ROOT / "lib" / "v1"
CORE, OPTIONAL = ("control", "delivery", "github"), ("ideas", "reports", "setup")  # github too: the core reaches everything it imports
NAMED = re.compile(rf"\blib\.v1\.(?:{'|'.join(OPTIONAL)})\b")  # in a string, whole or the start of one, as for importlib


def imported(path, root):
    """(line, dotted name) of everything a file imports, and of each string that names a module of an optional folder."""
    package = ("lib", "v1", *path.relative_to(root).parent.parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            start = package[: len(package) - node.level + 1] if node.level else ()
            base = ".".join([*start, *([node.module] if node.module else [])])
            yield from ((node.lineno, f"{base}.{a.name}") for a in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (m := NAMED.search(node.value)):
            yield node.lineno, m[0]


def leaks(root):
    """The places where the core uses an optional folder."""
    bad = ("lib.v1", *(f"lib.v1.{name}" for name in OPTIONAL))  # lib.v1 itself: every folder can be reached through it
    return [
        f"{path.relative_to(root)}:{line} uses {name}"
        for folder in CORE
        for path in sorted((root / folder).rglob("*.py"))
        for line, name in imported(path, root)
        if name in bad or name.startswith(tuple(f"{b}." for b in bad[1:]))
    ]


def test_the_core_imports_nothing_from_the_optional_folders():
    assert leaks(V1) == []


def test_the_scan_finds_every_kind_of_import():
    offenders = {
        "control/a.py": "from lib.v1.reports import telemetry\n",
        "control/b.py": "import lib.v1.setup.install\n",
        "control/stages/c.py": "def f():\n    from lib.v1.ideas.triage import near\n",
        "delivery/d.py": "from lib.v1 import ideas\n",
        "delivery/e.py": "from ..reports import digest\n",
        "delivery/stages/f.py": "from ...setup.install import Install\n",
        "delivery/g.py": "import importlib\nM = importlib.import_module('lib.v1.ideas.filing')\n",
        "delivery/h.py": "M = import_module(f'lib.v1.ideas.{name}')\n",
        "delivery/j.py": "M = import_module('lib.v1.ideas.' + name)\n",
        "delivery/k.py": "from lib import v1\nM = v1.ideas.filing\n",
        "github/i.py": "from lib.v1.reports.buttons import row\n",
    }
    fine = {
        "control/ok.py": "from lib.v1.delivery import claim\nfrom lib.v1 import github\nfrom . import events\nX = 'ideas', 'reports.md', 'setup.py'\n",
        "ideas/ok.py": "from lib.v1.reports import digest\n",
    }
    with tempfile.TemporaryDirectory() as d:
        for name, text in {**offenders, **fine}.items():
            (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / name).write_text(text)
        assert sorted(line.split(":")[0] for line in leaks(Path(d))) == sorted(offenders)


def test_every_module_is_in_one_of_the_six_folders():
    modules = [p.relative_to(V1) for p in V1.rglob("*.py")]
    assert {p.parts[0] for p in modules} == {*CORE, *OPTIONAL, "__init__.py"}
    for name in (*CORE, *OPTIONAL):
        lines = (V1 / name / "README.md").read_text(encoding="utf-8").splitlines()
        assert lines[0].startswith("# ") and len([line for line in lines[1:] if line]) == 2, name


def test_no_two_folders_have_a_command_or_a_stage_of_the_same_name():
    for kind in ("cmd", "stages"):
        names = Counter(p.name for p in V1.glob(f"*/{kind}/*.py"))
        assert names and max(names.values()) == 1, names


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
