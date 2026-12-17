#!/usr/bin/env bash
# Item 18: no personal name or home path in the plugin; site-drop archives an item (held, and
# passed-but-not-exported) with everything it has, removes refs/factory/<item> from the trusted repo
# after saving it as a bundle, writes the sidecar + `dropped` event, and site-run then refuses it.
# Stub mode only; temp AGENT_FACTORY_HOME; the "source" is a temp repo.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
# ---- 1. names out
! grep -rniE "eoin|/Users/" bin lib core agents skills templates finish docs README.md --exclude-dir=__pycache__ >/dev/null 2>&1; ok "no personal name or home path in plugin code or docs" $?
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
OUT="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-src.XXXXXX")" && pwd -P)"
trap 'rm -rf "${AGENT_FACTORY_HOME:?}" "${OUT:?}"' EXIT
export FACTORY_STUB=1
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
unset FACTORY_STUB_CHECKER
G() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c user.name=T -c user.email=t@t -c commit.gpgsign=false "$@"; }
bin/factory-install >/dev/null; ok "factory-install" $?
H="$AGENT_FACTORY_HOME"
ev() { python3 -I -c "
import json,sys
print(' '.join(json.loads(l)['stage'] for l in open('$H/events/$1.jsonl') if json.loads(l)['item']=='$2'))"; }

# ---- 2. a held item (local site)
bin/site-new test >/dev/null; S="$H/sites/test"
sed 's/^# .*/# Stuck one/' tests/fixtures/item-clear.md > "$S/inbox/stuck.md"
FACTORY_STUB_CHECKER=fail bin/site-run test >"$H/o1" 2>&1; [ $? = 1 ]; ok "an always-failing check holds the item" $?
git -C "$S/repo" rev-parse -q --verify refs/factory/stuck >/dev/null; ok "held item has refs/factory/stuck" $?
ls "$S/runs"/stuck-2*.md >/dev/null 2>&1 && [ -f "$S/inbox/taken/stuck.md" ] || [ -f "$S/inbox/stuck.md" ]; ok "item file and run records exist" $?
mkdir -p "$S/work/stuck"; bin/site-drop test stuck >"$H/o2" 2>&1; [ $? = 1 ] && [ -d "$S/work/stuck" ] && [ ! -d "$S/archive" ]; ok "refused while a run is in progress (work clone exists); nothing changed" $?
rmdir "$S/work/stuck"
bin/site-drop test nosuch >/dev/null 2>&1; [ $? = 1 ]; ok "unknown item refused" $?
bin/site-drop test "../x" >/dev/null 2>&1; [ $? = 2 ]; ok "bad name refused (exit 2)" $?
bin/site-drop test stuck --reason "not needed" >"$H/o3" 2>&1; rc=$?; cat "$H/o3"; [ $rc = 0 ]; ok "site-drop test stuck" $?
D="$(ls -d "$S/archive/dropped/stuck-"* | head -1)"
[ -f "$D/item.bundle" ] && [ -f "$D/dropped.json" ] && ls "$D/runs"/stuck-2*.md >/dev/null 2>&1 && ls "$D/runs"/stuck-2*.json >/dev/null 2>&1 && ls "$D/runs"/stuck-check-*.md >/dev/null 2>&1 && ls "$D/runs"/stuck-work*.tar.gz >/dev/null 2>&1 && ls "$D/item"/*stuck.md >/dev/null 2>&1; ok "archive holds bundle, item, records (md+json), item-check, work archive, sidecar" $?
git bundle verify "$D/item.bundle" >/dev/null 2>&1 && git bundle list-heads "$D/item.bundle" | grep -q "refs/factory/stuck"; ok "bundle is valid and holds refs/factory/stuck" $?
! git -C "$S/repo" rev-parse -q --verify refs/factory/stuck >/dev/null; ok "trusted repo no longer has refs/factory/stuck" $?
[ -z "$(ls "$S/runs"/stuck-* 2>/dev/null)" ] && [ ! -e "$S/inbox/taken/stuck.md" ] && [ ! -e "$S/inbox/stuck.md" ]; ok "nothing of the item is left in runs/ or inbox/" $?
python3 -I -c "
import json
d=json.load(open('$D/dropped.json'))
assert d['stage']=='dropped' and d['reason']=='not needed' and d['ref']=='refs/factory/stuck' and len(d['ref_sha'])==40, d"; ok "sidecar says dropped, with reason and the ref's sha" $?
[ "$(ev test stuck | awk '{print $NF}')" = dropped ]; ok "last event of the item is dropped" $?
grep '"item": "stuck"' "$H/events/test.jsonl" | tail -1 | grep -q '"actor": "person"'; ok "the dropped event's actor is a person" $?
cp "$D/item/inbox-taken-stuck.md" "$OUT/stuck.md"; bin/site-run test "$OUT/stuck.md" >"$H/o4" 2>&1; rc=$?; [ $rc != 0 ] && grep -q "dropped" "$H/o4"; ok "site-run of the dropped item's file refuses" $?
touch "$S/runs/stuck.approved"; bin/site-run test stuck >"$H/o5" 2>&1; rc=$?; [ $rc != 0 ] && grep -q "dropped" "$H/o5"; ok "site-run of the id (even with an approval marker) refuses" $?
rm "$S/runs/stuck.approved"
# a person puts it back in inbox/: it runs again (and drops again, getting a new archive)
sed 's/^# .*/# Stuck one again/' tests/fixtures/item-clear.md > "$S/inbox/stuck.md"
bin/site-run test >"$H/o6" 2>&1; ok "re-added to inbox/ by a person: it runs" $?
grep -q "outcome: done" "$S"/runs/stuck-2*.md; ok "the re-run completed" $?
bin/site-drop test stuck >/dev/null 2>&1; ok "a done (merged) item can be dropped too" $?
[ "$(ls -d "$S/archive/dropped/stuck-"* | wc -l | tr -d ' ')" = 2 ]; ok "two archives, none overwritten" $?

# ---- 3. an item that passed but is not exported (source site: held needs-approval)
SRC="$OUT/src"; mkdir -p "$SRC"; G -C "$SRC" init -q -b main; echo hi > "$SRC/a.txt"; G -C "$SRC" add a.txt; G -C "$SRC" commit -q -m one
bin/site-new tsrc --source "$SRC" >/dev/null 2>&1; ok "site-new with a source" $?
T="$H/sites/tsrc"; cp tests/fixtures/item-clear.md "$T/inbox/pending.md"
bin/site-run tsrc >"$H/o7" 2>&1; [ $? = 1 ] && grep -q needs-approval "$T"/runs/pending-2*.md; ok "passed item waits for approval (done, not exported)" $?
git -C "$T/repo" rev-parse -q --verify refs/factory/pending >/dev/null; ok "it has refs/factory/pending" $?
bin/site-approve tsrc pending >/dev/null 2>&1; ok "approved" $?
bin/site-drop tsrc pending --reason "changed my mind" >/dev/null 2>&1; ok "site-drop tsrc pending" $?
D2="$(ls -d "$T/archive/dropped/pending-"* | head -1)"
[ -f "$D2/item.bundle" ] && [ -f "$D2/runs/pending.approved" ] && ls "$D2/runs"/pending-2*.json >/dev/null 2>&1 && ls "$D2/item"/*pending.md >/dev/null 2>&1; ok "archive holds bundle, approval marker, records, item" $?
! git -C "$T/repo" rev-parse -q --verify refs/factory/pending >/dev/null; ok "trusted repo no longer has refs/factory/pending" $?
[ "$(ev tsrc pending | awk '{print $NF}')" = dropped ]; ok "event says dropped" $?
bin/site-run tsrc pending >"$H/o8" 2>&1; rc=$?; cat "$H/o8"; [ $rc != 0 ] && grep -q dropped "$H/o8"; ok "site-run of that id refuses (no approved run, no export)" $?
! G -C "$SRC" rev-parse -q --verify factory/pending >/dev/null; ok "nothing was exported to the source" $?
# no deletes: every archived file is still there
python3 -I -c "
import json
d=json.load(open('$D2/dropped.json'))
import os
assert all(os.path.lexists('$D2/'+m) for m in d['moved']), d"; ok "every file listed in the sidecar is in the archive" $?
exit $fail
