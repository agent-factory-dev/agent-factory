"""TEST ONLY: run bin/site-run with a stub builder that also changes paths (item 24a deny paths).

usage: python3 -I tests/deny_build.py <site-run args...>
$AGENT_FACTORY_HOME/deny-ops holds one step per line, done in the work clone after the stub's own commit, then
committed (every attempt):  write <path>   |   mv <from> <to>   |   ln <target> <path>   (a symlink)
site-run itself reads nothing of the kind: this wrapper loads it as a module and wraps its stub builder (lib/stub.py) from outside.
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
ops = Path(os.environ["AGENT_FACTORY_HOME"]) / "deny-ops"
real = sr.stub_lib.builder


def builder(g, run, item_id, work, attempt, *a, **k):
    out = real(g, run, item_id, work, attempt, *a, **k)
    steps = ops.read_text().splitlines() if ops.is_file() else []
    for step in steps:
        op, *args = step.split()
        if op == "write":
            (work / args[0]).parent.mkdir(parents=True, exist_ok=True)
            (work / args[0]).write_text(f"attempt {attempt}\n")
        elif op == "mv" and os.path.lexists(work / args[0]):  # done once: the next attempt works on the same branch
            (work / args[1]).parent.mkdir(parents=True, exist_ok=True)
            sr.sgit(run, work, "mv", args[0], args[1], write=[work])
        elif op == "ln":
            (work / args[1]).parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(work / args[1]):
                os.unlink(work / args[1])
            os.symlink(args[0], work / args[1])
    if steps:
        sr.sgit(run, work, "add", "-A", write=[work])
        sr.sgit(run, work, "commit", "-q", "--allow-empty", "-m", f"deny-ops attempt {attempt}", write=[work])
    return out


sr.stub_lib.builder = builder
sys.exit(sr.main(sys.argv[1:]))
