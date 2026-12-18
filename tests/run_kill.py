"""TEST ONLY: run bin/site-run and SIGKILL it at a chosen point, to test resuming after a kill.

usage: python3 -I tests/run_kill.py <site-run args...>
The test creates $AGENT_FACTORY_HOME/kill-at holding one of: item-check (after the item check ran), build
(after the builder session ended: its commits are in the work clone), check (after the checker session answered), stage
(after an area's agent stage session answered, item 24b), clone (after a resumed run's fresh work clone, before its first
step starts), finish-merge (after main
moved), finish-export (after the source got the branch). No file: a plain run. site-run itself reads
nothing of the kind; this wrapper loads it as a module and wraps its functions from outside.
"""

import importlib.machinery
import importlib.util
import os
import signal
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never leave a compiled site-run in bin/__pycache__
root = Path(__file__).resolve().parent.parent
path = str(root / "bin" / "site-run")
spec = importlib.util.spec_from_file_location("site_run", path, loader=importlib.machinery.SourceFileLoader("site_run", path))
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)
mark = Path(os.environ["AGENT_FACTORY_HOME"]) / "kill-at"
when = mark.read_text().strip() if mark.is_file() else ""


def after(owner, name):
    real = getattr(owner, name)

    def wrapped(*a, **k):
        out = real(*a, **k)
        os.kill(os.getpid(), signal.SIGKILL)
        return out

    setattr(owner, name, wrapped)


targets = {"item-check": (run, "check_item"), "build": (run, "real_builder"), "check": (run, "real_checker"),
           "stage": (run, "real_stage"), "clone": (run, "fresh_clone"),
           "finish-merge": (run, "merge_main"), "finish-export": (run.source, "export")}  # fmt: skip
if when:
    after(*targets[when])
sys.exit(run.main(sys.argv[1:]))
