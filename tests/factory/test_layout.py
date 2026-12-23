"""The six folders of the factory's code, and what the core may import. Run: `tests/run-all.sh --noclaude v1_layout`."""

import ast
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import FOLDERS

CORE, OPTIONAL = ("control", "delivery", "github"), ("ideas", "reports", "setup")  # github too: the core reaches everything it imports
# A string that names a module of an optional folder: a dotted name anywhere in it (a file name is not one), the start of one
# for importlib, or an import statement.
_ANY = f"(?:{'|'.join(OPTIONAL)})"
NAMED = re.compile(rf"(?<![\w./-]){_ANY}\.(?!(?:md|py|yaml|json|jsonl|txt)\b)\w|^{_ANY}\.$|\b(?:from|import)\s+{_ANY}\b")
IMPORTERS = ("import_module", "__import__")  # given a folder's bare name, these load it


def imported(path, root):
    """(line, dotted name) of everything a file imports, and of each string that names a module of an optional folder."""
    package = path.relative_to(root).parent.parts
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            start = package[: len(package) - node.level + 1] if node.level else ()
            base = ".".join([*start, *([node.module] if node.module else [])])
            yield from ((node.lineno, f"{base}.{a.name}") for a in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (m := NAMED.search(node.value)):
            yield node.lineno, re.search(_ANY, m[0])[0]
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) in IMPORTERS:
            yield from ((node.lineno, a.value) for a in node.args[:1] if isinstance(a, ast.Constant) and a.value in OPTIONAL)


def leaks(root):
    """The places where the core uses an optional folder."""
    return [
        f"{path.relative_to(root)}:{line} uses {name}"
        for folder in CORE
        for path in sorted((root / folder).rglob("*.py"))
        for line, name in imported(path, root)
        if name.split(".")[0] in OPTIONAL
    ]


def test_the_core_imports_nothing_from_the_optional_folders():
    assert leaks(ROOT) == []


def test_the_scan_finds_every_kind_of_import():
    offenders = {
        "control/a.py": "from reports import telemetry\n",
        "control/b.py": "import setup.install\n",
        "control/stages/c.py": "def f():\n    from ideas.triage import near\n",
        "delivery/d.py": "import ideas\n",
        "delivery/e.py": "from ..reports import digest\n",
        "delivery/stages/f.py": "from ...setup.install import Install\n",
        "delivery/g.py": "import importlib\nM = importlib.import_module('ideas.filing')\n",
        "delivery/h.py": "M = import_module(f'ideas.{name}')\n",
        "delivery/j.py": "M = import_module('ideas.' + name)\n",
        "delivery/k.py": "M = __import__('ideas')\n",
        "delivery/l.py": "CODE = 'from reports import digest'\n",
        "delivery/m.py": "COMMAND = 'python -m ideas.filing'\n",
        "github/i.py": "from reports.buttons import row\n",
    }
    fine = {
        "control/ok.py": "from delivery import claim\nimport github\nfrom . import events\nX = 'ideas', 'reports.md', 'docs/setup.py', 'Read the reports. Then stop.'\n",
        "ideas/ok.py": "from reports import digest\n",
    }
    with tempfile.TemporaryDirectory() as d:
        for name, text in {**offenders, **fine}.items():
            (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / name).write_text(text)
        assert sorted(line.split(":")[0] for line in leaks(Path(d))) == sorted(offenders)


def test_the_six_folders_are_packages_with_a_readme():
    assert sorted(FOLDERS) == sorted((*CORE, *OPTIONAL))
    for name in FOLDERS:
        assert (ROOT / name / "__init__.py").is_file(), name  # a package, so that none installed on the Mac takes its place
        lines = (ROOT / name / "README.md").read_text(encoding="utf-8").splitlines()
        assert lines[0].startswith("# ") and len([line for line in lines[1:] if line]) == 2, name


def test_the_installer_copies_the_six_folders():
    tree = ast.parse((ROOT / "bin" / "factory-install").read_text(encoding="utf-8"))
    extra = next(n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "EXTRA")
    assert set(FOLDERS) <= set(ast.literal_eval(extra))


def test_no_two_folders_have_a_command_or_a_stage_of_the_same_name():
    for kind in ("cmd", "stages"):
        names = Counter(p.name for d in FOLDERS for p in (ROOT / d / kind).glob("*.py"))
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
