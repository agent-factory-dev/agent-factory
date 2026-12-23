"""TEST ONLY: run bin/site-run with a builder that also changes paths (item 24a deny paths).

usage: python3 -I tests/deny_build.py <site-run args...>
$AGENT_FACTORY_HOME/deny-ops holds one step per line, done in the work clone after the builder session (the stub
claude, tests/stub_claude.py) made its own commit, then committed (every attempt):
  write <path>   |   mv <from> <to>   |   ln <target> <path>   (a symlink)
site-run itself reads nothing of the kind: this wrapper loads it as a module and wraps its real_builder from outside.
"""

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never leave a compiled site-run in bin/__pycache__
root = Path(__file__).resolve().parent.parent
path = str(root / "bin" / "site-run")
spec = importlib.util.spec_from_file_location("site_run", path, loader=importlib.machinery.SourceFileLoader("site_run", path))
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)
ops = Path(os.environ["AGENT_FACTORY_HOME"]) / "deny-ops"
real = sr.real_builder
GIT_ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@localhost"}  # fmt: skip


def git(work, *args):  # as the builder would, in its own work clone
    subprocess.run(["git", "-C", str(work), *args], env=GIT_ENV, check=True, capture_output=True)


def builder(site_dir, site, item_id, item_text, recipe, work, *a, **k):
    out = real(site_dir, site, item_id, item_text, recipe, work, *a, **k)
    attempt = sr.JOURNAL.get("attempt") if sr.JOURNAL else 1
    steps = ops.read_text().splitlines() if ops.is_file() else []
    for step in steps:
        op, *args = step.split()
        if op == "write":
            (work / args[0]).parent.mkdir(parents=True, exist_ok=True)
            (work / args[0]).write_text(f"attempt {attempt}\n")
        elif op == "mv" and os.path.lexists(work / args[0]):  # done once: the next attempt works on the same branch
            (work / args[1]).parent.mkdir(parents=True, exist_ok=True)
            git(work, "mv", args[0], args[1])
        elif op == "ln":
            (work / args[1]).parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(work / args[1]):
                os.unlink(work / args[1])
            os.symlink(args[0], work / args[1])
    if steps:
        git(work, "add", "-A")
        git(work, "commit", "-q", "--allow-empty", "-m", f"deny-ops attempt {attempt}")
    return out


sr.real_builder = builder
sys.exit(sr.main(sys.argv[1:]))
