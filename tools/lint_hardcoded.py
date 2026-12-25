#!/usr/bin/env python3
"""Fail when a module of the factory holds a value that belongs in the site config.

Scans the six folders of the factory's code (control.FOLDERS) and bin/factory only. Three things are flagged:
  - a number other than 0, 1, 2 (a limit, bar, count or interval), except inside a subscript or slice;
  - a quoted ontology name (a state, job type, block reason, source or timer limit), which must come from the ontology;
  - a model name, an effort level on a line that says effort, or a `--model`/`--effort`/`--fallback-model` flag,
    except in delivery/models.py (the config's `models` group holds them).
A line that must keep one ends with `# lint: ok <why>`.
usage: tools/lint_hardcoded.py [path ...]    exit 1 and one `file:line: why` per finding, else 0.
"""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from control import FOLDERS, ontology

SMALL = (0, 1, 2)
MARK = "# lint: ok"
MODELS = ROOT / "delivery" / "models.py"
MODEL = re.compile(
    r"(?<![a-z])(?:opus(?:plan)?|sonnet|haiku|fable)(?![a-z])|claude-(?:[a-z]+-)?\d|--(?:effort|model|fallback-model)\b", re.IGNORECASE
)
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def ontology_names(ont):
    names = {*ont.states, *ont.steps, *ont.jobtypes, *ont.block_reasons, *ont.sources}
    names |= {t["limit"] for t in ont.timeouts}
    return names


def scan(path, names):
    src = Path(path).read_text(encoding="utf-8")
    lines = src.splitlines()
    tree = ast.parse(src, str(path))
    skip = {
        id(n) for sub in ast.walk(tree) if isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Slice) for n in ast.walk(sub.slice)
    }
    docs = {
        id(b[0].value)
        for b in (getattr(n, "body", None) for n in ast.walk(tree))
        if b and isinstance(b, list) and isinstance(b[0], ast.Expr)
    }
    models_file = Path(path).resolve() == MODELS
    found = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Constant) or id(n) in skip or id(n) in docs:
            continue
        if MARK in lines[n.lineno - 1]:
            continue
        v = n.value
        if isinstance(v, int | float) and not isinstance(v, bool) and v not in SMALL:
            found.append((n.lineno, f"number {v!r} belongs in the site config"))
        elif isinstance(v, str) and v in names:
            found.append((n.lineno, f"ontology name {v!r} belongs in the ontology, not in code"))
        elif isinstance(v, str) and not models_file and (MODEL.search(v) or (v in EFFORTS and "effort" in lines[n.lineno - 1].lower())):
            found.append((n.lineno, f"{v!r}: models and effort come from delivery/models.py session_args()"))
    return found


def files(args):
    if args:
        return [Path(a) for a in args]
    return sorted(p for d in FOLDERS for p in (ROOT / d).rglob("*.py")) + [ROOT / "bin" / "factory"]


def main(argv):
    names = ontology_names(ontology.default())
    bad = 0
    for f in files(argv):
        for line, why in scan(f, names):
            print(f"{f}:{line}: {why}")
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
