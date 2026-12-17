#!/usr/bin/env bash
# Item 21c: kill-safety edges. Stub claude and temp AGENT_FACTORY_HOME only. Kills and faults come from outside:
# a wrapper written below loads bin/site-run as a module and patches it from outside (site-run reads nothing of
# the kind), or the test kill -9s site-run itself.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
H="$AGENT_FACTORY_HOME"
U="$$$RANDOM"  # in every process tag: two copies of this test never match each other's processes
gone() { ! pgrep -f "$1" >/dev/null; }
rec() { pgrep -f "$1" >> "$H/pids"; true; }  # remember the pids of processes this run started (its own tag)
reap_mine() {  # kill only pids this run recorded, and only while they still carry its tag (never by pattern)
  [ -f "$H/pids" ] || return 0
  while read -r p; do ps -o command= -p "$p" 2>/dev/null | grep -q "$U" && kill -9 "$p" 2>/dev/null; done < "$H/pids"; true; }
G3="[Pp]ython[^ ]* -c import os,time; os.fork.*3173.$U"  # the setsid grandchild of point 3
trap 'reap_mine; rm -rf "${H:?}"' EXIT
export FACTORY_STUB=1
unset FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
bin/factory-install >/dev/null; A="$H/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; S="$A/.factory"; R="$S/repo"
sed_site_file "$A" 's/items_per_day: 5/items_per_day: 100/'
item() { sed "s/^# .*/# $2/" tests/fixtures/item-clear.md > "$3/inbox/$1.md"; }
jget() { python3 -I -c "import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2]))" "$1/items/$2/journal.json" "$3"; }
jset() { python3 -I -c "import json,sys;p=sys.argv[1];d=json.load(open(p));d.update(json.loads(sys.argv[2]));json.dump(d,open(p,'w'))" "$1/items/$2/journal.json" "$3"; }
L="$H/log"; : > "$L"; run() { { echo "--- site-run $*"; bin/site-run "$@"; echo "rc=$?"; } >>"$L" 2>&1; }

# The wrapper (TEST ONLY): mode in $H/mode. kill-at=<stage> as tests/run_kill.py; ps-broken: /bin/ps cannot run;
# kill-child=<n>: SIGKILL at the n-th journal child() call, before it records anything; drop-between: a drop.json
# appears in every listed home right after the resume listing (a site-drop starting before the lock is taken).
cat > "$H/wrap.py" <<'PY'
import importlib.machinery, importlib.util, json, os, signal, subprocess, sys
from pathlib import Path
sys.dont_write_bytecode = True
root, args = Path(sys.argv[1]), sys.argv[2:]
path = str(root / "bin" / "site-run")
spec = importlib.util.spec_from_file_location("site_run", path, loader=importlib.machinery.SourceFileLoader("site_run", path))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
mode = (Path(os.environ["AGENT_FACTORY_HOME"]) / "mode").read_text().strip()
if mode == "ps-broken":
    real = subprocess.run
    def fake(cmd, *a, **k):
        if cmd and str(cmd[0]) == "/bin/ps":
            raise OSError("ps is broken (test)")
        return real(cmd, *a, **k)
    subprocess.run = fake
elif mode.startswith("kill-child="):
    n, real_child, calls = int(mode.split("=")[1]), m.journal.Journal.child, []
    def child(self, pid):
        calls.append(pid)
        if len(calls) == n:
            os.kill(os.getpid(), signal.SIGKILL)
        return real_child(self, pid)
    m.journal.Journal.child = child
elif mode.startswith("kill-at="):
    real_mm = m.merge_main
    def mm(*a, **k):
        out = real_mm(*a, **k)
        os.kill(os.getpid(), signal.SIGKILL)
    m.merge_main = mm
elif mode == "drop-between":
    real_u = m.items.unfinished
    def unfinished(site_dir, journal):
        out = real_u(site_dir, journal)
        for i in out:
            (Path(site_dir) / "items" / i / "drop.json").write_text(json.dumps({"state": "dropping"}))
        return out
    m.items.unfinished = unfinished
sys.exit(m.main(args))
PY
wrap() { echo "$1" > "$H/mode"; shift; { echo "--- wrap $(cat "$H/mode") $*"; python3 -I "$H/wrap.py" "$ROOT" "$@"; echo "rc=$?"; } >>"$L" 2>&1; rm -f "$H/mode"; }
killbuild() {  # leave an item unfinished at building (killed right after the stub builder committed)
  echo build > "$H/kill-at"; ( python3 -I tests/run_kill.py "$@" ) >>"$L" 2>&1; rm -f "$H/kill-at"; }

# ---- 1. reap(): ps fails -> the recorded group is killed anyway, and the item is held stuck (fail closed)
item p1 p1 "$S"; killbuild "$A"
( python3 -I -c "import os; os.setsid(); os.execv('/bin/sleep', ['sleep', '3171.$U'])" & )
for i in $(seq 50); do P1="$(pgrep -f "^sleep 3171.$U$")" && break; sleep 0.1; done; echo "$P1" >> "$H/pids"
jset "$S" p1 "{\"child\": {\"pid\": $P1, \"started\": \"$(LC_ALL=C ps -o lstart= -p "$P1")\"}}"
wrap ps-broken "$A"; sleep 0.3
gone "^sleep 3171.$U$"; ok "1: ps cannot run: the recorded child's group is killed anyway" $?
[ "$(jget "$S" p1 state)" = held ] && [ "$(jget "$S" p1 held_reason)" = stuck ] && grep -q "process table" "$S/items/p1/runs/"p1-2*.md; ok "1: ...and the item is held stuck (survivors cannot be ruled out)" $?

# ---- 2. a child is recorded before it runs: killed between its start and the record, it never ran, and is gone
AK="$H/areas/kw"; mkdir -p "$AK"; printf '# test\n' > "$AK/README.md"; bin/site-new "$AK" >/dev/null; approve_new "$AK"; K="$AK/.factory"
sed_site_file "$AK" 's/items_per_day: 5/items_per_day: 100/'
keeps() { _sfgit "$AK" cat-file blob main:factory.md > "$H/kw.md"; python3 -I -c "import sys; p, c = sys.argv[1:]; t = open(p).read().split('keeps_working:\n  - ', 1); open(p, 'w').write(t[0] + 'keeps_working:\n  - ' + c + '\n' + t[1].split('\n', 1)[1])" "$H/kw.md" "$1"; put_site_file "$AK" "$H/kw.md"; }
keeps "sh -c \"sleep 3172.$U & exit 0\""
item p2 p2 "$K"; wrap kill-child=2 "$AK"   # call 1: item-check; call 2: the keeps_working command
grep -q "^rc=137" <(tail -1 "$L"); ok "2: killed at the keeps_working command's record" $?
sleep 1; P2="$(pgrep -f "^sleep 3172.$U$")"; echo "$P2" >> "$H/pids"; [ -z "$P2" ]; ok "2: the unrecorded child did not run (it was still stopped)" $?
run "$AK"; sleep 0.3
[ "$(jget "$K" p2 state)" = done ] && gone "^sleep 3172.$U$" && gone "kill -STOP.*sleep 3172.$U"; ok "2: the rerun killed it and finished the item; nothing left running" $?
rec "^sleep 3172.$U$"
item p2d p2d "$K"; wrap kill-child=2 "$AK"; rec "kill -STOP.*sleep 3172.$U"; rec "^sleep 3172.$U$"
pgrep -f "kill -STOP.*sleep 3172.$U" >/dev/null; ok "drop: an item killed at its child's record has a stopped child" $?
bin/site-drop "$AK" p2d >>"$L" 2>&1; rc=$?; sleep 0.3
[ $rc = 0 ] && [ -d "$K/archive/dropped/p2d" ] && gone "kill -STOP.*sleep 3172.$U" && gone "^sleep 3172.$U$"; ok "drop: site-drop kills it (it holds the marker) before archiving; nothing of the item runs or waits" $?

# ---- 3. setsid grandchildren and processes in work/<id> are swept before work/<id> is used again
keeps "test -e $H/go || { python3 -c \"import os,time; os.fork() or (os.setsid(), time.sleep(3173.$U))\"; sleep 3174.$U; }"
item p3 p3 "$K"; bin/site-run "$AK" >>"$L" 2>&1 & SR=$!
for i in $(seq 300); do pgrep -f "^sleep 3174.$U$" >/dev/null && break; sleep 0.1; done; rec "$G3"; rec "^sleep 3174.$U$"
pgrep -f "$G3" >/dev/null; ok "3: a keeps_working command left a setsid grandchild" $?
kill -9 $SR; wait $SR 2>/dev/null; touch "$H/go"
run "$AK"; sleep 0.3
gone "$G3" && gone "^sleep 3174.$U$"; ok "3: kill -9 of site-run, rerun: the setsid grandchild (it holds the run's marker) is gone" $?
[ "$(jget "$K" p3 state)" = done ]; ok "3: ...and the item resumed to done" $?
item p3b p3b "$S"; killbuild "$A"
( cd "$S/work/p3b" && exec sleep 3175.$U & )  # like a person's shell or editor in the work clone
for i in $(seq 50); do P3B="$(pgrep -f "^sleep 3175.$U$")" && break; sleep 0.1; done; echo "$P3B" >> "$H/pids"
[ -n "$P3B" ]; ok "3: a process runs in the killed run's work/p3b" $?
run "$A"; sleep 0.3
[ "$(jget "$S" p3b state)" = held ] && [ "$(jget "$S" p3b held_reason)" = stuck ] && grep -q "$P3B sleep 3175.$U" "$S/items/p3b/runs/"p3b-2*.md; ok "3: a process found only by its cwd in work/p3b: held stuck, its pid and command in the record" $?
! gone "^sleep 3175.$U$" && [ -d "$S/work/p3b" ]; ok "3: ...it is not killed, and its folder is left as it is" $?
python3 -I - "$ROOT" <<'PY'; ok "3: lsof exiting non-zero (even with output), printing an unknown line or nothing is never trusted" $?
import importlib.util, os, sys
s = importlib.util.spec_from_file_location("sandbox", sys.argv[1] + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
real = sb.subprocess.run
class R:
    def __init__(self, rc, out): self.returncode, self.stdout, self.stderr = rc, out, b""
good = f"p{os.getpid()}\nf3\nn/tmp/x\n".encode()
for rc, out in ((1, good), (0, good + b"zjunk\n"), (0, b"")):
    sb.subprocess.run = lambda cmd, *a, _r=R(rc, out), **k: _r if cmd[0] == "/usr/sbin/lsof" else real(cmd, *a, **k)
    assert sb._lsof_under(["/tmp/x"]) is None, (rc, out)
    killed, why = sb.leftovers("/tmp/x", [])
    assert killed == [] and "process table" in why, why
sb.subprocess.run = real
PY

# ---- 4. too many tries at finish, but main already has the checked commit: done, not held
item p4 p4 "$S"; wrap kill-at=finish-merge "$A"
jset "$S" p4 '{"tries": 3}'
run "$A"
[ "$(jget "$S" p4 state)" = done ] && [ "$(git -C "$R" log --oneline main | grep -c 'Merge item-p4$')" = 1 ]; ok "4: a stage tried 3 times whose merge already happened ends done (merged once)" $?

# ---- 5. the resume path re-checks drop.json after taking the lock
item p5 p5 "$S"; killbuild "$A"
wrap drop-between "$A"
[ "$(jget "$S" p5 state)" = running ] && [ "$(jget "$S" p5 stage)" = building ] && grep -q "nothing to run" "$L"; ok "5: an item whose drop began after the listing is not resumed" $?
rm "$S/items/p5/drop.json"; run "$A"; [ "$(jget "$S" p5 state)" = done ]; ok "5: ...it resumes once the drop.json is gone" $?

# ---- 6. a missing journal: held stuck, unless the home has no state at all (only item.md, no ref)
mkdir -p "$S/items/p6/runs"; cp tests/fixtures/item-clear.md "$S/items/p6/item.md"; echo old > "$S/items/p6/runs/p6-note.md"
run "$A"; [ "$(jget "$S" p6 state)" = held ] && [ "$(jget "$S" p6 held_reason)" = stuck ] && grep -q "journal is missing" "$S/items/p6/runs/"p6-2*.md; ok "6: no journal but a runs/ folder: held stuck" $?
mkdir -p "$S/items/p6b"; cp tests/fixtures/item-clear.md "$S/items/p6b/item.md"
run "$A"; [ "$(jget "$S" p6b state)" = done ]; ok "6: only item.md (killed right after the take): run as queued" $?
grep -q "missing journal holds the item" docs/item-home.md; ok "6: docs/item-home.md says the same" $?

# ---- 7. ids are valid git ref components (the one id rule, lib/lock.py valid)
python3 -I - "$ROOT" <<'PY'; ok "7: the id rule refuses what git refuses (a..b, x.lock, end., .x) and every plain() id passes git" $?
import importlib.util, subprocess, sys
def load(n):
    s = importlib.util.spec_from_file_location(n, f"{sys.argv[1]}/lib/{n}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
lock, items = load("lock"), load("items")
for bad in ("a..b", "x.lock", "end.", ".x", "a b", "a~b"):
    assert not lock.valid(bad), bad
for name in ("a..b", "x.lock", "end.", "...", "odd name!", "x.lock.", "ok-1.2", "a@{b}", "-"):
    i = items.plain(name)
    assert lock.valid(i), (name, i)
    assert subprocess.run(["git", "check-ref-format", f"refs/factory/{i}"]).returncode == 0, (name, i)
PY
printf '# Dots\n\n## Done when\n- [ ] The file dots.txt exists.\n' > "$S/inbox/a..b.lock.md"; run "$A"
[ "$(jget "$S" a-b-lock state)" = done ]; ok "7: inbox file a..b.lock.md runs as a-b-lock to done" $?
bin/site-run "$A" x.lock >/dev/null 2>&1; [ $? = 2 ]; ok "7: site-run refuses the id x.lock" $?

[ $fail = 0 ] || { echo "---- log"; cat "$L"; }
exit $fail
