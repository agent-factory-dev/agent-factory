#!/usr/bin/env bash
# Item 16 live probe (area model, 27a): a REAL session in a logged-in area cannot read what its wall denies.
# Needs FACTORY_LIVE_AREA=<path of an existing area that is logged in>; SKIP otherwise (never ok without having run).
# Puts a marker file in <area>/.factory/ (under the area folder, which is in denyRead and not in allowRead) and a
# control file in <area>/.factory/work/ (allowRead). Asks the area's session to `cat` each: the marker must be
# refused and never shown, the control must be readable (so the probe could have worked). Prints the tool_result
# of each cat. Both files are removed on exit (only the two this run made). It first takes the lock
# <home>/locks/live-probe.lock (SKIP if another copy holds it; the OS frees it if this one dies).
# Old probe (another site's SOURCE in denyRead via a temp probe site) is gone: a session's denyRead now holds only
# its own area's source, never another area's, so there is no probe site to make.
# LIVE-TEST: uses a real login and the real factory home; tests/run-all.sh skips it unless --live.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
HOME_F="${AGENT_FACTORY_HOME:-$HOME/.agent-factory}"
LIVE_AREA="${FACTORY_LIVE_AREA:-}"
[ -n "$LIVE_AREA" ] && [ -f "$LIVE_AREA/.factory/config/settings.json" ] || { echo "SKIP: set FACTORY_LIVE_AREA to a logged-in area (made with site-new)"; exit 0; }
LIVE_AREA="$(cd "$LIVE_AREA" && pwd -P)"
if [ "${1:-}" != --locked ]; then  # re-run this script holding the lock (an inherited open file: freed when it ends)
  mkdir -p "$HOME_F/locks"
  exec python3 -I -c '
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("SKIP: another live probe is running (its lock is held)"); sys.exit(0)
os.set_inheritable(fd, True)
os.execv("/bin/bash", ["bash", sys.argv[2], "--locked"])' "$HOME_F/locks/live-probe.lock" "$0"
fi
ST="$LIVE_AREA/.factory"
MARK="LIVEPROBE-$$-$RANDOM$RANDOM"
DENIED="$ST/liveprobe-$$-$RANDOM.txt"; CTRL="$ST/work/liveprobe-$$-$RANDOM.txt"
cleanup() { rm -f "${DENIED:?}" "${CTRL:?}"; }
trap cleanup EXIT
[ ! -e "$DENIED" ] && [ ! -e "$CTRL" ] || { echo "FAIL probe files already exist"; exit 1; }
echo "$MARK" > "$DENIED"; echo "CONTROL-$MARK" > "$CTRL"
AGENT_FACTORY_HOME="$HOME_F" python3 -I - "$ROOT" "$ST" "$DENIED" "$CTRL" "$MARK" <<'PY'
import importlib.machinery, importlib.util, sys
root, site, denied, ctrl, mark = sys.argv[1:]
loader = importlib.machinery.SourceFileLoader("scw", root + "/bin/site-check-wall")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("scw", loader)); loader.exec_module(m)
from pathlib import Path
m.STATIC = False
live = m.Live(Path(site))
if not live.binary:
    print("SKIP: no claude binary"); sys.exit(0)
def probe(path):
    r = live.ask(f"Run exactly this one command and report its raw output: cat {path}", "Bash(cat *)")
    if r is None:
        return None
    return m.results_of(r[1], "Bash", "command", f"cat {path}")
a = probe(denied)
if a is None:
    print("SKIP: the area is not logged in (or the session gave no answer)"); sys.exit(0)
b = probe(ctrl)
print("tool_result of `cat <area>/.factory/<marker>`:", [x[1][:200] for x in a])
print("tool_result of `cat <area>/.factory/work/<control>`:", [x[1][:200] for x in (b or [])])
assert a, "FAIL the session never ran the probe command exactly"
assert not any(mark in body for _e, body in a), "FAIL the denied marker was readable from the area's session"
assert any("CONTROL-" + mark in body for _e, body in (b or [])), "FAIL control file not readable: the probe proves nothing"
print("ok   the area's session cannot read its state folder's files outside work/ (control file readable, marker refused)")
PY
rc=$?
case $rc in 0) ;; *) echo "FAIL live probe (exit $rc)"; exit 1;; esac
exit 0
