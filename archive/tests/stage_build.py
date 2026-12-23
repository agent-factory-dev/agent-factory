"""TEST ONLY: run bin/site-run with steps that log their order and can be told to fail (item 24b stages).

usage: python3 -I tests/stage_build.py <site-run args...>
Appends one line per step to $AGENT_FACTORY_HOME/stage-log: "building <item>", "checking-work <item> <kind> every=<yes|no>",
"stage <name> <item>". $AGENT_FACTORY_HOME/stage-fail holds lines "<what> once|always": <what> is a stage name (it
answers SEND BACK on attempt 1, or always), or "every" (the checker answers SEND BACK quoting the every-kind Checks it
was given). The sessions are the stub claude's (tests/stub_claude.py, named by FACTORY_CLAUDE). site-run itself reads
nothing of the kind: this wrapper loads it as a module and wraps its real_builder, real_checker and real_stage.
"""

import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never leave a compiled site-run in bin/__pycache__
root = Path(__file__).resolve().parent.parent
path = str(root / "bin" / "site-run")
spec = importlib.util.spec_from_file_location("site_run", path, loader=importlib.machinery.SourceFileLoader("site_run", path))
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)
H = Path(os.environ["AGENT_FACTORY_HOME"])
fails = dict(ln.split() for ln in (H / "stage-fail").read_text().splitlines() if ln.strip()) if (H / "stage-fail").is_file() else {}
real_builder, real_checker, real_stage = sr.real_builder, sr.real_checker, sr.real_stage


def log(line):
    with (H / "stage-log").open("a") as f:
        f.write(line + "\n")


def attempt():
    return int(sr.JOURNAL.get("attempt") or 1) if sr.JOURNAL else 1


def failing(what):
    return fails.get(what) == "always" or (fails.get(what) == "once" and attempt() == 1)


def builder(site_dir, site, item_id, *a, **k):
    log(f"building {item_id}")
    return real_builder(site_dir, site, item_id, *a, **k)


def checker(site_dir, site, item_id, item_text, recipe, kind, diff, repo):
    prompt = sr.kinds.checker_prompt(item_id, item_text, recipe, kind, diff)
    every = recipe.every_kind and f"Checks for every kind (from the site recipe, verbatim; judged too): {recipe.every_kind}" in prompt
    log(f"checking-work {sr.kinds.item_kind(item_text)} {kind} every={'yes' if every else 'no'}")
    if every and failing("every"):
        return f"SEND BACK\n\n(stub) the every-kind check fails: {recipe.every_kind}", 50
    return real_checker(site_dir, site, item_id, item_text, recipe, kind, diff, repo)


def stage(site_dir, site, item_id, item_text, recipe, kind, st, diff, repo):
    log(f"stage {st.name} {item_id}")
    out = real_stage(site_dir, site, item_id, item_text, recipe, kind, st, diff, repo)
    if failing(st.name):
        return f"SEND BACK\n\n(stub) stage {st.name}: its check is not met.", 50
    return out


sr.real_builder, sr.real_checker, sr.real_stage = builder, checker, stage
sys.exit(sr.main(sys.argv[1:]))
