"""TEST ONLY: run bin/site-check-wall with a shorter time limit for each static row's command.

usage: python3 -I tests/wall_timeout.py <seconds> <site-check-wall args...>
site-check-wall itself reads nothing of the kind (its limit is a fixed 60 s): this wrapper loads it as a module and
replaces its static_timeout() from outside.
"""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never leave a compiled site-check-wall in bin/__pycache__
path = str(Path(__file__).resolve().parent.parent / "bin" / "site-check-wall")
spec = importlib.util.spec_from_file_location("site_check_wall", path, loader=importlib.machinery.SourceFileLoader("site_check_wall", path))
wall = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wall)
seconds = float(sys.argv[1])
wall.static_timeout = lambda: seconds
sys.argv = [path, *sys.argv[2:]]
sys.exit(wall.main())
