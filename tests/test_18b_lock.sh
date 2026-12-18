#!/usr/bin/env bash
# Item 18 (send-back), on item 21's item home: site-run and site-drop share one OS lock per item (lib/lock.py).
# A drop is refused while a run holds it (item-check phase, building, finish), a kill -9 frees it, a half-done
# drop is left alone by the queue (and refused by name) until site-drop finishes it. A compiled stub `claude`
# plays the sessions (and sleeps when asked); temp AGENT_FACTORY_HOME only.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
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
  if [ -f "$H/slow-build" ]; then touch "$H/started-build"; n=0; while [ ! -e "$H/release" ] && [ $n -lt 300 ]; do sleep 0.1; n=$((n+1)); done; fi
  n=$(basename "$PWD"); echo built > "built-$n.txt"; git add -A >/dev/null 2>&1; $G commit -qm built >/dev/null 2>&1
  printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"built","usage":{}}' ;;
*agent-factory:checker*) printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"PASS\n\nok","usage":{}}' ;;
*) if [ -f "$H/slow-check" ]; then touch "$H/started-check"; n=0; while [ ! -e "$H/release" ] && [ $n -lt 300 ]; do sleep 0.1; n=$((n+1)); done; fi
  printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"{\"questions\": [], \"kind\": \"Task\"}","usage":{}}' ;;
esac
SH
chmod +x "$H/builder.sh"
if ! tests/make-stub-claude.sh "$H/claude-stub" "$H/builder.sh"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
A="$H/areas/test"; TA="$H/areas/tsrc"; mkdir -p "$A"; printf "# test\n" > "$A/README.md"
A="$H/areas/test"; TA="$H/areas/tsrc"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; bin/factory-install >/dev/null; bin/factory-install --area "$A" >/dev/null; S="$A/.factory"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
waitfor() { for _ in $(seq 300); do [ -e "$1" ] && return 0; sleep 0.1; done; return 1; }  # 30 s: slow when many tests run at once
state() { python3 -I -c "import json,sys;print(json.load(open(sys.argv[1]))['state'])" "$1"; }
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
touch "$H/slow-check"; item chk; bin/site-run "$A" >"$H/o1" 2>&1 &
RUN=$!; waitfor "$H/started-check"; ok "run is in the item-check phase" $?
bin/site-drop "$A" chk >"$H/d1" 2>&1; [ $? = 1 ] && grep -q "being run or dropped" "$H/d1" && [ ! -e "$S/archive/dropped" ] && [ -f "$S/items/chk/item.md" ]; ok "drop refused in the item-check phase; nothing moved" $?
bin/site-run "$A" chk >"$H/o1b" 2>&1; [ $? = 2 ] && grep -q "being run or dropped" "$H/o1b"; ok "a second site-run of the same item refuses (exit 2)" $?
touch "$H/release"; wait $RUN; rm -f "$H/slow-check" "$H/release"
grep -q "outcome: done" "$S"/items/chk/runs/chk-2*.md; ok "the first run finished normally" $?
bin/site-drop "$A" chk >/dev/null 2>&1; ok "once the run has ended, the drop works" $?
bin/site-run "$A" chk >"$H/o1c" 2>&1; [ $? != 0 ] && grep -q "dropped" "$H/o1c"; ok "no resurrection: site-run of the dropped id refuses" $?

# ---- 2. building phase
touch "$H/slow-build"; item bld; bin/site-run "$A" >"$H/o2" 2>&1 &
RUN=$!; waitfor "$H/started-build"; ok "run is in the building phase" $?
bin/site-drop "$A" bld >"$H/d2" 2>&1; [ $? = 1 ] && grep -q "being run or dropped" "$H/d2" && [ -d "$S/work/bld" ] && [ ! -e "$S/archive/dropped/bld" ]; ok "drop refused while building; nothing moved" $?
touch "$H/release"; wait $RUN; rm -f "$H/slow-build" "$H/release"
git -C "$S/repo" rev-parse -q --verify refs/factory/bld >/dev/null && grep -q "outcome: done" "$S"/items/bld/runs/bld-2*.md; ok "the run finished; its ref is intact" $?

# ---- 3. finish: a held-for-approval item; a holder stands in for the finishing run
SRC="$OUT/src"; mkdir -p "$SRC"; G -C "$SRC" init -q -b main; echo hi > "$SRC/a.txt"; printf -- '---\nsite: tsrc\nversion: 1\nsettings:\n  finish: export\n---\n\n## Kinds of work\n### Task\n- For: any piece of work this site takes.\n- Checks: every "Done when" line of the item is met and shown by a command or a file.\n' > "$SRC/factory.md"; G -C "$SRC" add a.txt factory.md; G -C "$SRC" commit -q -m one
mkdir -p "$TA"; bin/site-new "$TA" --source "$SRC" >/dev/null 2>&1; approve_new "$TA"; bin/factory-install --area "$TA" >/dev/null
T="$TA/.factory"; cp tests/fixtures/item-clear.md "$T/inbox/pend.md"
bin/site-run "$TA" >/dev/null 2>&1; bin/site-approve "$TA" pend >/dev/null 2>&1; ok "item approved, waiting to finish" $?
S0="$S"; S="$T"; holder pend > "$H/h3"; for _ in $(seq 100); do grep -q held "$H/h3" 2>/dev/null && break; sleep 0.1; done; grep -q held "$H/h3"
bin/site-drop "$TA" pend >"$H/d3" 2>&1; [ $? = 1 ] && grep -q "being run or dropped" "$H/d3" && [ -f "$T/items/pend/approved" ] && git -C "$T/repo" rev-parse -q --verify refs/factory/pend >/dev/null; ok "drop refused while the finish holds the lock; approval and ref intact" $?
bin/site-run "$TA" pend >"$H/o3" 2>&1; [ $? = 2 ] && grep -q "being run or dropped" "$H/o3"; ok "a second resume refuses while the lock is held" $?
{ kill -9 %1; wait %1; } 2>/dev/null
python3 -I -c "
import importlib.util,sys
from pathlib import Path
s=importlib.util.spec_from_file_location('l','lib/lock.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
m.acquire(Path(sys.argv[1]),'pend')" "$T"; ok "kill -9 of the holder frees the lock" $?
S="$S0"

# ---- 4. a drop a crash left half-done: left alone by the queue, refused by name, finished by site-drop
item half; FACTORY_STUB=1 bin/site-run "$A" "$S/inbox/half.md" >/dev/null 2>&1
echo 1 > "$H/kill-after"; ( python3 -I tests/drop_kill.py "$A" half ) >/dev/null 2>&1; rm "$H/kill-after"
[ "$(state "$S/items/half/drop.json")" = dropping ]; ok "a drop killed after step 1 is left in state dropping" $?
bin/site-run "$A" half >"$H/o4" 2>&1; [ $? != 0 ] && grep -q "site-drop $A half" "$H/o4"; ok "site-run of a half-dropped item is refused, with the command to finish it" $?
bin/site-drop "$A" half >/dev/null 2>&1; ok "site-drop finishes it" $?
D="$(ls -d "$S"/archive/dropped/half/*)"
[ "$(state "$D/drop.json")" = dropped ] && ls "$D/runs"/half-2*.md >/dev/null 2>&1 && ! git -C "$S/repo" rev-parse -q --verify refs/factory/half >/dev/null; ok "finished in its archive: state dropped, records there, ref gone" $?
item half; FACTORY_STUB=1 bin/site-run "$A" >"$H/o5" 2>&1; grep -q "^Record:" "$H/o5" && [ -f "$S/items/half-2/item.md" ]; ok "re-added by a person: it runs again as half-2 (not refused)" $?
exit $fail
