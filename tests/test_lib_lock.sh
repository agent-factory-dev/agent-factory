#!/usr/bin/env bash
# lib/lock.py, one holder at a time: the lock of the loop, of the session starter and of the project tool.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

python3 -I - "$ROOT" "$H" <<'PY'; ok "a second process is refused while the lock is held, and gets it when the holder is killed; names git refuses are refused" $?
import importlib.util, subprocess, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("m", sys.argv[1] + "/lib/lock.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
home = Path(sys.argv[2])
hold = """import importlib.util, sys, time
from pathlib import Path
s = importlib.util.spec_from_file_location("m", sys.argv[1] + "/lib/lock.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
fh = m.acquire(Path(sys.argv[2]), "one"); print("held", flush=True); time.sleep(60)"""
p = subprocess.Popen([sys.executable, "-I", "-c", hold, *sys.argv[1:3]], stdout=subprocess.PIPE, text=True)
try:
    assert p.stdout.readline() == "held\n"
    try:
        m.acquire(home, "one")
    except m.Locked:
        pass
    else:
        raise AssertionError("two holders")
    m.acquire(home, "two").close()  # another name is free
finally:
    p.kill(); p.wait()
m.acquire(home, "one").close()
for bad in ("a..b", "x.lock", "end.", ".x", "a b", "a~b", "a/b", ""):
    assert not m.valid(bad), bad
assert m.valid("ok-1.2")
PY
exit $fail
