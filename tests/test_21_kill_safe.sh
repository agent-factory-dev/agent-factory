#!/usr/bin/env bash
# Item 21: kill-safe runs, the item home, time limits. Stub claude (compiled, never the owner's) and temp
# AGENT_FACTORY_HOME only. Kills come from outside: tests/run_kill.py wraps site-run and SIGKILLs it at a point
# named by a file this test makes (site-run reads nothing of the kind).
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
OUT="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-src.XXXXXX")" && pwd -P)"  # a source may not sit in the factory home
trap 'rm -rf "${AGENT_FACTORY_HOME:?}" "${OUT:?}"' EXIT
H="$AGENT_FACTORY_HOME"
export FACTORY_STUB=1
unset FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
bin/factory-install >/dev/null; A="$H/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; bin/factory-install --area "$A" >/dev/null; S="$A/.factory"; R="$S/repo"
sed_site_file "$A" 's/items_per_day: 5/items_per_day: 100/'
item() { sed "s/^# .*/# $2/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
jget() { python3 -I -c "import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2]))" "$S/items/$1/journal.json" "$2"; }
killrun() { echo "$1" > "$H/kill-at"; shift; ( python3 -I tests/run_kill.py "$@" ) >"$H/k.out" 2>&1; rc=$?; rm -f "$H/kill-at"; [ $rc = 137 ]; }
merges() { git -C "$R" log --oneline main | grep -c "Merge item-$1\$"; }
L="$H/log"; : > "$L"; run() { { echo "--- site-run $*"; bin/site-run "$@"; echo "rc=$?"; } >>"$L" 2>&1; }

# ---- 1. kill -9 at each stage of a local-merge run; a plain rerun ends done, one merge, one record of each run
for at in item-check build check finish-merge; do
  it="k-$at"; item "$it" "$it"
  killrun "$at" "$A"; ok "killed at $at" $?
  [ "$(jget "$it" state)" = running ] && [ ! -e "$S/inbox/$it.md" ] && [ -f "$S/items/$it/item.md" ]; ok "$at: journal unfinished, the item in its home (not lost)" $?
  run "$A"
  [ "$(jget "$it" state)" = done ]; ok "$at: rerun resumes it to done" $?
  [ "$(merges "$it")" = 1 ]; ok "$at: exactly one merge commit" $?
  [ "$(git -C "$R" show "main:stub-$it.txt" | grep -c 'attempt 1')" = 1 ]; ok "$at: the builder's work is in main once" $?
  [ "$(jget "$it" budget_day)" = "$(date -u +%Y%m%d)" ]; ok "$at: budget day written (counted)" $?
done
grep -q "already merged" "$S/items/k-finish-merge/runs/"k-finish-merge-2*.md; ok "finish-merge: the rerun saw main already merged and did not merge again" $?
grep -q "resumed after a stop at: building" "$S/items/k-build/runs/"k-build-2*.md; ok "the resumed record names the stage it redid" $?

# ---- 2. budget counts a killed run: items_per_day 1, killed item resumed (not counted twice), next one over budget
sed_site_file "$A" 's/items_per_day: 100/items_per_day: 1/'
mkdir -p "$H/old" && mv "$S/items" "$H/old/items-1" && mkdir "$S/items"  # (a test's own folder: a new day's count)
item bud1 bud1; killrun build "$A"; ok "budget: bud1 killed while building" $?
item bud2 bud2; touch -t 200001010000 "$S/inbox/bud2.md"
run "$A"; [ "$(jget bud1 state)" = done ]; ok "budget: bud1 resumed to done (not counted again)" $?
bin/site-run "$A" >>"$L" 2>&1; rc=$?
[ $rc = 7 ] && [ -f "$S/inbox/bud2.md" ] && [ ! -e "$S/items/bud2" ]; ok "budget: bud2 waits in the inbox, exit 7 (the killed run counted)" $?
mv "$S/inbox/bud2.md" "$H/old/"  # (out of the way of the next sections)
sed_site_file "$A" 's/items_per_day: 1$/items_per_day: 100/'; mv "$S/items" "$H/old/items-2"; mv "$H/old/items-1" "$S/items"

# ---- 3. a stage killed 3 times is held stuck with a record
item k3 k3; for i in 1 2 3; do killrun build "$A"; done
run "$A"; [ "$(jget k3 state)" = held ] && [ "$(jget k3 held_reason)" = stuck ] && grep -q "started 3 times" "$S/items/k3/runs/"k3-2*.md; ok "killed 3 times at build: held stuck with a record" $?

# ---- 4. export: kill after the export, rerun: done, the branch once, at the checked commit
G() { git -c core.hooksPath=/dev/null -c user.name=T -c user.email=t@t -c commit.gpgsign=false "$@"; }
SRC="$OUT/src"; mkdir -p "$SRC"; G -C "$SRC" init -q -b main; echo hi > "$SRC/a.txt"; G -C "$SRC" add a.txt; G -C "$SRC" commit -q -m one
sed 's/^site: .*/site: ex/; s/^  finish: local-merge$/  finish: export/' templates/factory.md > "$SRC/factory.md"; G -C "$SRC" add factory.md; G -C "$SRC" commit -q -m site-file
AE="$H/areas/ex"; mkdir -p "$AE"; bin/site-new "$AE" --source "$SRC" >/dev/null 2>&1; approve_new "$AE"; bin/factory-install --area "$AE" >/dev/null; E="$AE/.factory"
sed 's/^# .*/# ex1/' tests/fixtures/item-clear.md > "$E/inbox/ex1.md"
bin/site-run "$AE" >>"$L" 2>&1; [ $? = 1 ] && [ "$(python3 -I -c "import json;print(json.load(open('$E/items/ex1/journal.json'))['held_reason'])")" = needs-approval ]; ok "export: held needs-approval" $?
bin/site-approve "$AE" ex1 >/dev/null; ok "export: approved" $?
killrun finish-export "$AE" ex1; ok "export: killed right after the export" $?
T="$(git -C "$E/repo" rev-parse refs/factory/ex1)"
[ "$(G -C "$SRC" rev-parse factory/ex1)" = "$T" ]; ok "export: the branch is in the source" $?
bin/site-run "$AE" >>"$L" 2>&1; ok "export: plain rerun resumes it" $?
[ "$(python3 -I -c "import json;print(json.load(open('$E/items/ex1/journal.json'))['state'])")" = done ] && grep -q "already exported" "$E/items/ex1/runs/"ex1-2*.md; ok "export: done, and the rerun saw it already exported (not twice)" $?
[ "$(G -C "$SRC" reflog show --format=%H factory/ex1 | wc -l | tr -d ' ')" = 1 ] && [ "$(G -C "$SRC" rev-parse main)" = "$(G -C "$SRC" rev-parse main@{0})" ]; ok "export: the branch was written once; source main untouched" $?
ls "$E/items/ex1/"approved-used-* >/dev/null 2>&1 && [ ! -e "$E/items/ex1/approved" ]; ok "export: the approval is kept as approved-used-<time>" $?

# ---- 5. name clash, re-add after drop, re-add during a run, not logged in, a bad name: every file kept, all run
item clash clash1; run "$A"; item clash clash2; run "$A"
[ "$(jget clash state)" = done ] && [ "$(jget clash-2 state)" = done ] && grep -q '"item": "clash-2".*the name clash was in use' "$H/events/$(cat "$A/.factory/id").jsonl"; ok "a clashing name gets a new id (clash-2), told in an event; both ran" $?
grep -q "# clash1" "$S/items/clash/item.md" && grep -q "# clash2" "$S/items/clash-2/item.md"; ok "both files kept, nothing overwritten" $?
item dr dr1; FACTORY_STUB_CHECKER=fail run "$A"; bin/site-drop "$A" dr >/dev/null 2>&1; ok "drop dr" $?
item dr dr2; run "$A"; [ "$(jget dr-2 state)" = done ] && [ -f "$S/archive/dropped/dr/"*/item.md ]; ok "re-add after a drop: a new id that runs; the dropped one stays archived" $?
item busy busy1; killrun build "$A"; ok "busy killed while building (unfinished)" $?
python3 -I -c "
import fcntl,os,sys,time
f=open(sys.argv[1],'w'); fcntl.flock(f, fcntl.LOCK_EX); open(sys.argv[2],'w').close(); time.sleep(30)" "$S/locks/busy.lock" "$H/locked" & HOLD=$!
for i in $(seq 50); do [ -e "$H/locked" ] && break; sleep 0.1; done
item busy busy2; run "$A"
[ "$(jget busy-2 state)" = done ] && [ "$(jget busy state)" = running ]; ok "re-add during a run (lock held): the new file runs as busy-2, the running one is left alone" $?
kill $HOLD; wait $HOLD 2>/dev/null
run "$A"; [ "$(jget busy state)" = done ]; ok "...and the first one resumes once its lock is free" $?
cat > "$H/nologin.sh" <<'SH'
#!/bin/sh
echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1
SH
chmod +x "$H/nologin.sh"
tests/make-stub-claude.sh "$H/claude-nologin" "$H/nologin.sh"
item lg lg; (unset FACTORY_STUB; FACTORY_CLAUDE="$H/claude-nologin" bin/site-run "$A" >"$H/lg.out" 2>&1); rc=$?
[ $rc = 3 ] && [ "$(jget lg state)" = held ] && [ "$(jget lg held_reason)" = needs-login ] && [ ! -e "$S/inbox/lg.md" ] && [ -f "$S/items/lg/item.md" ]; ok "not logged in: exit 3, held needs-login, the item in its home" $?
run "$A"; [ "$(jget lg state)" = done ]; ok "not logged in: the next run (logged in) resumes it" $?
printf '# Odd name\n\n## Done when\n- [ ] The file odd.txt exists in the repo root.\n' > "$S/inbox/odd name!.md"; run "$A"
[ "$(jget odd-name- state)" = done ]; ok "a file name with spaces runs under a plain id (odd-name-)" $?
item hd hd; killrun build "$A"; echo 1 > "$H/kill-after"; ( python3 -I tests/drop_kill.py "$A" hd ) >/dev/null 2>&1; rm -f "$H/kill-after"
item next next; run "$A"; [ "$(jget next state)" = done ] && [ -f "$S/items/hd/drop.json" ]; ok "a half-done drop does not block the queue" $?
bin/site-drop "$A" hd >/dev/null 2>&1; [ -f "$S/archive/dropped/hd/"*/item.md ]; ok "...and site-drop finishes it later" $?
[ -z "$(ls "$S/inbox")" ]; ok "inbox is empty: every file became an item" $?
n_items="$(ls "$S/items" | wc -l | tr -d ' ')"; held_or_done="$(cat "$S"/items/*/journal.json | grep -cE '"state": "(done|held)"')"
[ "$n_items" = "$held_or_done" ]; ok "every item ended done or held ($held_or_done of $n_items)" $?

# ---- 6. a stage over its time limit is stopped and held stuck; an old inbox file is reported once
cat > "$H/slow.sh" <<'SH'
#!/bin/sh
case "$*" in *agent-factory:builder*) echo $$ > "SLOWPID"; exec sleep 47.SLEEPTAG;; esac
printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"ok\n{\"questions\": [], \"kind\": \"Task\"}","usage":{"input_tokens":1}}'
SH
T47="$$$RANDOM"; sed -i "" -e "s/SLEEPTAG/$T47/" -e "s|SLOWPID|$H/slow.pid|" "$H/slow.sh"; chmod +x "$H/slow.sh"; tests/make-stub-claude.sh "$H/claude-slow" "$H/slow.sh"
sed_site_file "$A" 's/^  finish: local-merge$/&\
  stage_minutes.building: 0.05/'
item slow slow; t0=$(date +%s)
(unset FACTORY_STUB; FACTORY_CLAUDE="$H/claude-slow" bin/site-run "$A" >"$H/slow.out" 2>&1); rc=$?; t1=$(date +%s)
[ $rc = 1 ] && [ "$(jget slow held_reason)" = stuck ] && grep -q "time limit: building" "$S/items/slow/runs/"slow-2*.md; ok "a builder over its limit (3 s): held stuck, 'time limit' in the record" $?
[ $((t1 - t0)) -lt 40 ] && ! pgrep -f "sleep 47.$T47" >/dev/null; ok "the stage was stopped (its process is gone; took $((t1 - t0)) s)" $?
item old old; touch -t 200001010000 "$S/inbox/old.md"
bin/site-run "$A" no-such-item >"$H/w1" 2>&1; bin/site-run "$A" no-such-item >"$H/w2" 2>&1
grep -q "waiting: old.md has waited" "$H/w1" && [ "$(grep -c '"file": "old.md"' "$S/notify-outbox.jsonl")" = 1 ]; ok "an inbox file older than wait_hours is reported, written once to notify-outbox.jsonl" $?

# ---- 7. site-new moves an older site (inbox/taken/, runs/, drops/) into items/; a held item stays held and approvable
AM="$H/areas/mig"; mkdir -p "$AM"; printf '# test\n' > "$AM/README.md"; bin/site-new "$AM" >/dev/null; approve_new "$AM"; M="$AM/.factory"; sed_site_file "$AM" 's/  merge: amber/  merge: red/'
sed 's/^# .*/# old held/' tests/fixtures/item-clear.md > "$M/inbox/oh.md"; bin/site-run "$AM" >/dev/null 2>&1
sed 's/^# .*/# old done/' tests/fixtures/item-clear.md > "$M/inbox/od.md"; sed_site_file "$AM" 's/  merge: red/  merge: amber/'; bin/site-run "$AM" >/dev/null 2>&1
sed_site_file "$AM" 's/  merge: amber/  merge: red/'
mkdir -p "$M/inbox/taken" "$M/runs" "$M/drops" "$H/aside"; echo old > "$M/inbox/taken/lost.md"; echo '{}' > "$M/drops/x.drop.json"; echo junk > "$M/runs/notes.txt"
for i in oh od; do mv "$M/items/$i/item.md" "$M/inbox/taken/$i.md"; mv "$M/items/$i/runs/"* "$M/runs/"; mv "$M/items/$i/journal.json" "$H/aside/$i.json"; rmdir "$M/items/$i/runs" "$M/items/$i"; done
mv "$M/runs/oh-work.tar.gz" "$M/work/oh-work.tar.gz" 2>/dev/null; before="$(cd "$M" && find inbox/taken runs work drops -type f | wc -l | tr -d ' ')"
TIP="$(git -C "$M/repo" rev-parse refs/factory/oh)"
bin/site-run "$AM" >"$H/m0" 2>&1; [ $? = 2 ] && grep -q "run site-new " "$H/m0"; ok "site-run refuses a site in the old layout (exit 2, says run site-new)" $?
bin/site-new "$AM" >"$H/m1" 2>&1; ok "site-new migrates (exit 0)" $?
[ -f "$M/items/oh/item.md" ] && ls "$M/items/oh/runs/"oh-2*.json "$M/items/oh/runs/"oh-check-*.md >/dev/null && [ -f "$M/items/lost/item.md" ] && [ ! -e "$M/runs" ] && [ ! -e "$M/inbox/taken" ] && [ ! -e "$M/drops" ]; ok "items moved into items/<id>/; old folders gone from their places" $?
after="$(cd "$M" && find items -type f ! -name journal.json ! -name "notified*" | wc -l | tr -d ' ')"; arch="$(cd "$M" && find archive/layout-* -type f | wc -l | tr -d ' ')"
[ $((after + arch)) = "$before" ] && [ -f "$M"/archive/layout-*/runs/notes.txt ] && [ -f "$M"/archive/layout-*/drops/x.drop.json ]; ok "every old file is in items/ or the layout archive ($after + $arch = $before)" $?
mj() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(d['state'], d.get('held_reason',''))" "$M/items/$1/journal.json"; }
[ "$(mj oh)" = "held needs-approval" ] && [ "$(mj od)" = "done " ] && [ "$(mj lost)" = "migrated " ]; ok "journals from the newest sidecar: held needs-approval, done; no record: migrated (never resumed by itself)" $?
bin/site-new "$AM" >"$H/m2" 2>&1 && grep -q "already complete" "$H/m2"; ok "site-new again: nothing to do" $?
bin/site-approve "$AM" oh >/dev/null 2>&1 && bin/site-run "$AM" oh >"$H/m3" 2>&1; ok "the migrated held item is approved and finished" $?
git -C "$M/repo" log --oneline main | grep -q "Merge item-oh" && [ "$(git -C "$M/repo" rev-parse 'main^2')" = "$TIP" ]; ok "...merged at the commit the checker passed" $?
bin/site-run "$AM" >"$H/m4" 2>&1; [ $? = 0 ] && grep -q "nothing to run" "$H/m4"; ok "a migrated item without a record is not run by itself" $?
[ $fail = 0 ] || { echo "---- log"; cat "$L" "$H/k.out" "$H/slow.out"; }
exit $fail
