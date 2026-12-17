#!/usr/bin/env bash
# Item 16 live probe: a REAL session in test-b cannot read another site's source. Runs only when test-b exists
# in the real factory home and is logged in (SKIP otherwise, never ok without having run). Makes a temp site
# `probe-src` whose source is a temp repo holding a marker; asks test-b's session to `cat` the marker (must be
# refused, marker never shown) and a control file outside any source (must be readable, so the probe could
# have worked). Prints the tool_result of each cat. Removes probe-src and restores test/test-b settings.json.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
HOME_F="${AGENT_FACTORY_HOME:-$HOME/.agent-factory}"
[ -f "$HOME_F/sites/test-b/config/settings.json" ] || { echo "SKIP: no test-b site in $HOME_F"; exit 0; }
BASE="${TMPDIR:-/tmp}"
T="$(cd "$(mktemp -d "$BASE/factory-liveprobe.XXXXXX")" && pwd -P)"
bk="$T/settings-backup"; mkdir -p "$bk"
for s in test test-b; do [ -f "$HOME_F/sites/$s/config/settings.json" ] && cp "$HOME_F/sites/$s/config/settings.json" "$bk/$s.json"; done
cleanup() {
  rm -rf "${HOME_F:?}/sites/probe-src"
  for s in test test-b; do [ -f "$bk/$s.json" ] && cp "$bk/$s.json" "$HOME_F/sites/$s/config/settings.json"; done
  rm -rf "${T:?}"
}
trap cleanup EXIT
SRC="$T/src"; CTRL="$T/control"; mkdir -p "$SRC" "$CTRL"
git -c core.hooksPath=/dev/null -C "$SRC" init -q -b main
MARK="LIVEPROBE-$$-$RANDOM$RANDOM"
echo "$MARK" > "$SRC/marker.txt"; echo "CONTROL-$MARK" > "$CTRL/control.txt"
git -c core.hooksPath=/dev/null -C "$SRC" add marker.txt
git -c core.hooksPath=/dev/null -c user.name=T -c user.email=t@t -c commit.gpgsign=false -C "$SRC" commit -q -m m
AGENT_FACTORY_HOME="$HOME_F" python3 -I bin/site-new probe-src --source "$SRC" >/dev/null 2>"$T/err" || { cat "$T/err"; echo "FAIL site-new probe-src"; exit 1; }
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
