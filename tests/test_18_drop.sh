#!/usr/bin/env bash
# Item 18 (on item 21's item home): no personal name or home path in the plugin; site-drop archives an item's
# home (held, and passed-but-not-exported) with everything in it, removes refs/factory/<item> after saving it
# as a bundle, writes drop.json + a `dropped` event, and site-run then refuses that id. A file put back in
# inbox/ is a new item (a new id). Stub mode only; temp AGENT_FACTORY_HOME; the "source" is a temp repo.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
# ---- 1. names out
! grep -rniE "eoin|/Users/" bin lib core agents skills templates finish docs README.md tests .claude-plugin --exclude-dir=__pycache__ --exclude=test_18_drop.sh >/dev/null 2>&1; ok "no personal name or home path in plugin code or docs" $?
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
print(' '.join(json.loads(l)['stage'] for l in open(sys.argv[1]) if json.loads(l)['item']==sys.argv[2]))" "$H/events/$(cat "$H/areas/$1/.factory/id").jsonl" "$2"; }


# ---- 2. a held item (local site)
A="$H/areas/test"; TA="$H/areas/tsrc"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; S="$A/.factory"
sed 's/^# .*/# Stuck one/' tests/fixtures/item-clear.md > "$S/inbox/stuck.md"
FACTORY_STUB_CHECKER=fail bin/site-run "$A" >"$H/o1" 2>&1; [ $? = 1 ]; ok "an always-failing check holds the item" $?
git -C "$S/repo" rev-parse -q --verify refs/factory/stuck >/dev/null; ok "held item has refs/factory/stuck" $?
ls "$S/items/stuck/runs"/stuck-2*.md >/dev/null 2>&1 && [ -f "$S/items/stuck/item.md" ]; ok "item file and run records are in its home" $?
bin/site-drop "$A" nosuch >/dev/null 2>&1; [ $? = 1 ]; ok "unknown item refused" $?
bin/site-drop "$A" "../x" >/dev/null 2>&1; [ $? = 2 ]; ok "bad name refused (exit 2)" $?
bin/site-drop "$A" stuck --reason "not needed" >"$H/o3" 2>&1; rc=$?; cat "$H/o3"; [ $rc = 0 ]; ok "site-drop test stuck" $?
D="$(ls -d "$S/archive/dropped/stuck/"* | head -1)"
[ -f "$D/item.bundle" ] && [ -f "$D/drop.json" ] && [ -f "$D/journal.json" ] && ls "$D/runs"/stuck-2*.md >/dev/null 2>&1 && ls "$D/runs"/stuck-2*.json >/dev/null 2>&1 && ls "$D/runs"/stuck-check-*.md >/dev/null 2>&1 && ls "$D/runs"/stuck-work*.tar.gz >/dev/null 2>&1 && [ -f "$D/item.md" ]; ok "archive holds bundle, item, journal, records (md+json), item-check, work archive, drop.json" $?
git bundle verify "$D/item.bundle" >/dev/null 2>&1 && git bundle list-heads "$D/item.bundle" | grep -q "refs/factory/stuck"; ok "bundle is valid and holds refs/factory/stuck" $?
! git -C "$S/repo" rev-parse -q --verify refs/factory/stuck >/dev/null; ok "trusted repo no longer has refs/factory/stuck" $?
[ ! -e "$S/items/stuck" ]; ok "nothing of the item is left in items/" $?
python3 -I -c "
import json
d=json.load(open('$D/drop.json'))
assert d['state']=='dropped' and d['reason']=='not needed' and d['ref']=='refs/factory/stuck' and len(d['ref_sha'])==40, d"; ok "drop.json says dropped, with reason and the ref's sha" $?
[ "$(ev test stuck | awk '{print $NF}')" = dropped ]; ok "last event of the item is dropped" $?
grep '"item": "stuck"' "$H/events/$(cat "$A/.factory/id").jsonl" | tail -1 | grep -q '"actor": "person"'; ok "the dropped event's actor is a person" $?
bin/site-run "$A" stuck >"$H/o5" 2>&1; rc=$?; [ $rc != 0 ] && grep -q "dropped" "$H/o5"; ok "site-run of the dropped id refuses" $?
bin/site-drop "$A" stuck >"$H/o5b" 2>&1; [ $? = 1 ] && grep -q "already dropped" "$H/o5b"; ok "dropping it again: refused, already dropped" $?
# a person puts it back in inbox/: it runs again as a new id (and drops again, getting its own archive)
sed 's/^# .*/# Stuck one again/' tests/fixtures/item-clear.md > "$S/inbox/stuck.md"
bin/site-run "$A" >"$H/o6" 2>&1; ok "re-added to inbox/ by a person: it runs" $?
grep -q "outcome: done" "$S"/items/stuck-2/runs/stuck-2-2*.md; ok "the re-run completed as stuck-2" $?
bin/site-drop "$A" stuck-2 >/dev/null 2>&1; ok "a done (merged) item can be dropped too" $?
[ -d "$S/archive/dropped/stuck-2" ] && [ "$(ls -d "$S/archive/dropped/stuck/"* | wc -l | tr -d ' ')" = 1 ]; ok "each has its own archive, none overwritten" $?

# ---- 3. an item that passed but is not exported (source site: held needs-approval)
SRC="$OUT/src"; mkdir -p "$SRC"; G -C "$SRC" init -q -b main; echo hi > "$SRC/a.txt"; printf -- '---\nsite: tsrc\nversion: 1\nsettings:\n  finish: export\n---\n\n## Kinds of work\n### Task\n- For: any piece of work this site takes.\n- Checks: every "Done when" line of the item is met and shown by a command or a file.\n' > "$SRC/factory.md"; G -C "$SRC" add a.txt factory.md; G -C "$SRC" commit -q -m one
mkdir -p "$TA"; bin/site-new "$TA" --source "$SRC" >/dev/null 2>&1; approve_new "$TA"
ok "site-new with a source" $?
T="$TA/.factory"; cp tests/fixtures/item-clear.md "$T/inbox/pending.md"
bin/site-run "$TA" >"$H/o7" 2>&1; [ $? = 1 ] && grep -q needs-approval "$T"/items/pending/runs/pending-2*.md; ok "passed item waits for approval (done, not exported)" $?
git -C "$T/repo" rev-parse -q --verify refs/factory/pending >/dev/null; ok "it has refs/factory/pending" $?
bin/site-approve "$TA" pending >/dev/null 2>&1; ok "approved" $?
bin/site-drop "$TA" pending --reason "changed my mind" >/dev/null 2>&1; ok "site-drop tsrc pending" $?
D2="$(ls -d "$T/archive/dropped/pending/"* | head -1)"
[ -f "$D2/item.bundle" ] && [ -f "$D2/approved" ] && ls "$D2/runs"/pending-2*.json >/dev/null 2>&1 && [ -f "$D2/item.md" ]; ok "archive holds bundle, approval marker, records, item" $?
! git -C "$T/repo" rev-parse -q --verify refs/factory/pending >/dev/null; ok "trusted repo no longer has refs/factory/pending" $?
[ "$(ev tsrc pending | awk '{print $NF}')" = dropped ]; ok "event says dropped" $?
bin/site-run "$TA" pending >"$H/o8" 2>&1; rc=$?; cat "$H/o8"; [ $rc != 0 ] && grep -q dropped "$H/o8"; ok "site-run of that id refuses (no approved run, no export)" $?
! G -C "$SRC" rev-parse -q --verify factory/pending >/dev/null; ok "nothing was exported to the source" $?
exit $fail
