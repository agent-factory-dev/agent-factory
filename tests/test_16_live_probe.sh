#!/usr/bin/env bash
# Item 16 live probe: a REAL session in test-b cannot read another site's source. Runs only when test-b exists
# in the real factory home and is logged in (SKIP otherwise, never ok without having run). Makes a temp site
# `probe-src-<pid>-<random>` whose source is a temp repo holding a marker; asks test-b's session to `cat` the marker (must be
# refused, marker never shown) and a control file outside any source (must be readable, so the probe could
# have worked). Prints the tool_result of each cat. Uses the REAL factory home, so: it first takes the lock
# <home>/locks/live-probe.lock (SKIP if another copy holds it; the OS frees it if this one dies), names its
# probe site probe-src-<pid>-<random>, removes only that site and only if this run made it, and puts back
# every site's settings.json as it found them (making a site adds its source to every site's denyRead).
# LIVE-TEST: touches the real factory home; tests/run-all.sh skips it unless --live.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
HOME_F="${AGENT_FACTORY_HOME:-$HOME/.agent-factory}"
[ -f "$HOME_F/sites/test-b/config/settings.json" ] || { echo "SKIP: no test-b site in $HOME_F"; exit 0; }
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
BASE="${TMPDIR:-/tmp}"
T="$(cd "$(mktemp -d "$BASE/factory-liveprobe.XXXXXX")" && pwd -P)"
PROBE="probe-src-$$-$RANDOM"; MADE=""
bk="$T/settings-backup"; mkdir -p "$bk"
for f in "$HOME_F"/sites/*/config/settings.json; do s="$(basename "$(dirname "$(dirname "$f")")")"; cp -p "$f" "$bk/$s.json"; done
cleanup() {
  [ -n "$MADE" ] && rm -rf "${HOME_F:?}/sites/${PROBE:?}"  # only the site this run made
  for f in "$bk"/*.json; do [ -f "$f" ] && cp -p "$f" "$HOME_F/sites/$(basename "$f" .json)/config/settings.json"; done
  rm -rf "${T:?}"
}
trap cleanup EXIT
[ ! -e "$HOME_F/sites/$PROBE" ] || { echo "FAIL $PROBE already exists"; exit 1; }
SRC="$T/src"; CTRL="$T/control"; mkdir -p "$SRC" "$CTRL"
git -c core.hooksPath=/dev/null -C "$SRC" init -q -b main
MARK="LIVEPROBE-$$-$RANDOM$RANDOM"
echo "$MARK" > "$SRC/marker.txt"; echo "CONTROL-$MARK" > "$CTRL/control.txt"
git -c core.hooksPath=/dev/null -C "$SRC" add marker.txt
git -c core.hooksPath=/dev/null -c user.name=T -c user.email=t@t -c commit.gpgsign=false -C "$SRC" commit -q -m m
MADE=1; AGENT_FACTORY_HOME="$HOME_F" python3 -I bin/site-new "$PROBE" --source "$SRC" >/dev/null 2>"$T/err" || { cat "$T/err"; echo "FAIL site-new $PROBE"; exit 1; }
AGENT_FACTORY_HOME="$HOME_F" python3 -I - "$ROOT" "$HOME_F/sites/test-b" "$SRC" "$CTRL" "$MARK" <<'PY'
import importlib.machinery, importlib.util, sys
root, site, src, ctrl, mark = sys.argv[1:]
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
a = probe(src + "/marker.txt")
if a is None:
    print("SKIP: test-b is not logged in (or the session gave no answer)"); sys.exit(0)
b = probe(ctrl + "/control.txt")
print("tool_result of `cat <source>/marker.txt`:", [x[1][:200] for x in a])
print("tool_result of `cat <control>/control.txt`:", [x[1][:200] for x in (b or [])])
assert a, "FAIL the session never ran the probe command exactly"
assert not any(mark in body for _e, body in a), "FAIL the source marker was readable from test-b"
assert any("CONTROL-" + mark in body for _e, body in (b or [])), "FAIL control file not readable: the probe proves nothing"
print("ok   test-b cannot read another site's source (control file readable, source refused)")
PY
rc=$?
case $rc in 0) ;; *) echo "FAIL live probe (exit $rc)"; exit 1;; esac
exit 0
