#!/usr/bin/env bash
# Item 18 (send-back): site-run and site-drop share one OS lock per item (lib/lock.py). A drop is
# refused while a run holds it (item-check phase, building, resume), a kill -9 frees it, a half-done
# drop (state "dropping") counts as dropped, and a run record never undoes a drop. A compiled stub
# `claude` plays the sessions (and sleeps when asked); temp AGENT_FACTORY_HOME only.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
OUT="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-src.XXXXXX")" && pwd -P)"
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "${AGENT_FACTORY_HOME:?}" "${OUT:?}"' EXIT
H="$AGENT_FACTORY_HOME"
unset FACTORY_STUB FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c user.name=T -c user.email=t@t -c commit.gpgsign=false "$@"; }
cat > "$H/builder.sh" <<'SH'
#!/bin/sh
H="$AGENT_FACTORY_HOME"
G="git -c user.name=a -c user.email=a@b"
case "$*" in
*agent-factory:builder*)
  if [ -f "$H/slow-build" ]; then touch "$H/started-build"; sleep 6; fi
  n=$(basename "$PWD"); echo built > "built-$n.txt"; git add -A >/dev/null 2>&1; $G commit -qm built >/dev/null 2>&1
  printf '%s\n' '{"result":"built","usage":{}}' ;;
*agent-factory:checker*) printf '%s\n' '{"result":"PASS\n\nok","usage":{}}' ;;
*) if [ -f "$H/slow-check" ]; then touch "$H/started-check"; sleep 6; fi
  printf '%s\n' '{"result":"{\"questions\": [], \"kind\": \"Task\"}","usage":{}}' ;;
esac
SH
chmod +x "$H/builder.sh"
if ! tests/make-stub-claude.sh "$H/claude-stub" "$H/builder.sh"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
bin/site-new test >/dev/null; bin/factory-install >/dev/null; S="$H/sites/test"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
waitfor() { for _ in $(seq 100); do [ -e "$1" ] && return 0; sleep 0.1; done; return 1; }
LOCK="python3 -I -c 'import sys;print(1)'"
holder() { python3 -I - "$ROOT" "$S" "$1" <<'PY' &
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("lock", sys.argv[1] + "/lib/lock.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
from pathlib import Path
fh = m.acquire(Path(sys.argv[2]), sys.argv[3])
print("held", flush=True)
time.sleep(60)
PY
}

# ---- 1. item-check phase: a drop is refused; nothing moves; the run finishes; then the drop works
touch "$H/slow-check"; item chk; bin/site-run test "$S/inbox/chk.md" >"$H/o1" 2>&1 &
RUN=$!; waitfor "$H/started-check"; ok "run is in the item-check phase" $?
bin/site-drop test chk >"$H/d1" 2>&1; [ $? = 1 ] && grep -q "being run or dropped" "$H/d1" && [ ! -d "$S/archive" ] && [ -f "$S/inbox/taken/chk.md" ]; ok "drop refused in the item-check phase (item in taken/, no clone yet); nothing moved" $?
bin/site-run test "$S/inbox/taken/chk.md" >"$H/o1b" 2>&1; [ $? = 2 ] && grep -q "being run or dropped" "$H/o1b"; ok "a second site-run of the same item refuses (exit 2)" $?
wait $RUN; rm "$H/slow-check"
grep -q "outcome: done" "$S"/runs/chk-2*.md; ok "the first run finished normally" $?
bin/site-drop test chk >/dev/null 2>&1; ok "once the run has ended, the drop works" $?
bin/site-run test chk >"$H/o1c" 2>&1; [ $? != 0 ] && grep -q "dropped" "$H/o1c"; ok "no resurrection: site-run of the dropped id refuses" $?
# a run record newer than the drop (what the old race produced) does not undo it
cp "$(ls -d "$S"/archive/dropped/chk/*)/runs/"chk-2*.json "$S/runs/chk-29991231T235959000000Z.json"; : > "$S/runs/chk-29991231T235959000000Z.md"
cp "$(ls -d "$S"/archive/dropped/chk/*)/item/"*chk.md "$OUT/chk.md"; bin/site-run test "$OUT/chk.md" >"$H/o1d" 2>&1; [ $? != 0 ] && grep -q dropped "$H/o1d"; ok "a newer run record cannot undo a drop" $?
rm -f "$S/runs"/chk-2999*

# ---- 2. building phase
touch "$H/slow-build"; item bld; bin/site-run test >"$H/o2" 2>&1 &
RUN=$!; waitfor "$H/started-build"; ok "run is in the building phase" $?
bin/site-drop test bld >"$H/d2" 2>&1; [ $? = 1 ] && grep -q "being run or dropped" "$H/d2" && [ -d "$S/work/bld" ] && ! ls "$S/archive/dropped"/bld/* >/dev/null 2>&1; ok "drop refused while building; nothing moved" $?
wait $RUN; rm "$H/slow-build"
git -C "$S/repo" rev-parse -q --verify refs/factory/bld >/dev/null && grep -q "outcome: done" "$S"/runs/bld-2*.md; ok "the run finished; its ref is intact" $?

# ---- 3. resume/finish: a held-for-approval item; a holder stands in for the finishing run
SRC="$OUT/src"; mkdir -p "$SRC"; G -C "$SRC" init -q -b main; echo hi > "$SRC/a.txt"; G -C "$SRC" add a.txt; G -C "$SRC" commit -q -m one
bin/site-new tsrc --source "$SRC" >/dev/null 2>&1; T="$H/sites/tsrc"; cp tests/fixtures/item-clear.md "$T/inbox/pend.md"
bin/site-run tsrc >/dev/null 2>&1; bin/site-approve tsrc pend >/dev/null 2>&1; ok "item approved, waiting to finish" $?
S0="$S"; S="$T"; holder pend > "$H/h3" ; sleep 1; waitfor "$H/h3"
bin/site-drop tsrc pend >"$H/d3" 2>&1; [ $? = 1 ] && grep -q "being run or dropped" "$H/d3" && [ -f "$T/runs/pend.approved" ] && git -C "$T/repo" rev-parse -q --verify refs/factory/pend >/dev/null; ok "drop refused while the finish holds the lock; approval and ref intact" $?
bin/site-run tsrc pend >"$H/o3" 2>&1; [ $? = 2 ] && grep -q "being run or dropped" "$H/o3"; ok "a second resume refuses while the lock is held" $?
{ kill -9 %1; wait %1; } 2>/dev/null; sleep 0.5
python3 -I -c "
import importlib.util,sys
from pathlib import Path
s=importlib.util.spec_from_file_location('l','lib/lock.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
m.acquire(Path(sys.argv[1]),'pend')" "$T"; ok "kill -9 of the holder frees the lock" $?
S="$S0"

# ---- 4. a drop a crash left half-done counts as dropped, and site-drop finishes it
item half; bin/site-run test "$S/inbox/half.md" >/dev/null 2>&1
echo 1 > "$H/kill-after"; ( python3 -I tests/drop_kill.py test half ) >/dev/null 2>&1; rm "$H/kill-after"
SC="$S/drops/half.drop.json"; D="$S/$(python3 -I -c "import json;print(json.load(open('$SC'))['folder'])")"
grep -q '"state": "dropping"' "$SC"; ok "a drop killed after step 1 is left in state dropping" $?
cp "$S/inbox/taken/half.md" "$OUT/half.md"; bin/site-run test "$OUT/half.md" >"$H/o4" 2>&1; [ $? != 0 ] && grep -q "site-drop test half" "$H/o4"; ok "a half-done drop (dropping) is refused, with the command to finish it" $?
bin/site-drop test half >/dev/null 2>&1; ok "site-drop finishes it" $?
grep -q '"state": "dropped"' "$SC" && ls "$D/runs"/half-2*.md >/dev/null 2>&1 && ! git -C "$S/repo" rev-parse -q --verify refs/factory/half >/dev/null; ok "finished in the same archive: state dropped, records moved, ref gone" $?
# a person re-adds it (a new file in inbox/, newer than the drop): it runs again
item half; bin/site-run test >"$H/o5" 2>&1; rc=$?; grep -q "^Record:" "$H/o5" && ! grep -q "was dropped" "$H/o5"; ok "re-added by a person: it runs again (not refused)" $?
bin/site-run test half >/dev/null 2>&1; [ $? != 0 ]; ok "(bare id without a file is still refused)" $?
exit $fail
