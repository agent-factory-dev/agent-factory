"""Stages: one module per stage in this folder. A stage module has `handles` (a list of Status names) and
`run(item)`; the loop calls it for each item in one of those states. Files starting with `_` are not stages.
Adding a file adds a stage: no other edit. Two stages may not handle the same state."""

import importlib.util
import sys
from pathlib import Path

from lib.v1 import ontology

STAGE_DIR = Path(__file__).resolve().parent


def discover(stage_dir=None):
    """{stage name: module}; every `handles` name is checked against the ontology."""
    onto = ontology.default()
    found, owner = {}, {}
    for f in sorted(Path(stage_dir or STAGE_DIR).glob("*.py")):
        if f.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"factory_stage_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod  # so a @dataclass in the file works
        spec.loader.exec_module(mod)
        for need in ("handles", "run"):
            if not hasattr(mod, need):
                raise ontology.OntologyError(f"{f}: a stage module needs `{need}`")
        for state in mod.handles:
            onto.state(state)
            if state in owner:
                raise ontology.OntologyError(f"state {state} is handled by both {owner[state]} and {f.stem}")
            owner[state] = f.stem
        found[f.stem] = mod
    return found


def dispatch(items, stages=None):
    """items: (item, status) pairs. Calls each handling stage's run(item); returns [(stage name, item)] in call order."""
    stages = discover() if stages is None else stages
    called = []
    for item, status in items:
        for name, mod in stages.items():
            if status in mod.handles:
                mod.run(item)
                called.append((name, item))
    return called
