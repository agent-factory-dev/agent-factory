"""TEST ONLY: run bin/site-drop and SIGKILL it right after a chosen step, to test crash recovery.

usage: python3 -I tests/drop_kill.py <site-drop args...>
The test creates $AGENT_FACTORY_HOME/kill-after holding N (kill after step N of 6 finishes) or `move` (kill
after the first file move). No file: a plain run. site-drop itself reads nothing of the kind; this
wrapper loads it as a module and wraps its STEPS and move() from outside.
"""

import importlib.machinery
import importlib.util
import os
import signal
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
path = str(root / "bin" / "site-drop")
spec = importlib.util.spec_from_file_location("site_drop", path, loader=importlib.machinery.SourceFileLoader("site_drop", path))
drop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drop)
mark = Path(os.environ["AGENT_FACTORY_HOME"]) / "kill-after"
when = mark.read_text().strip() if mark.is_file() else ""


def die():
    os.kill(os.getpid(), signal.SIGKILL)


if when == "move":
    real = drop.move

    def move(*a):
        real(*a)
        die()

    drop.move = move
elif when:
    n = int(when)
    real = drop.STEPS[n - 1]

    def wrapped(c):
        real(c)
        die()

    drop.STEPS[n - 1] = wrapped
sys.exit(drop.main(sys.argv[1:]))
