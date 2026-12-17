#!/usr/bin/env bash
# Item 18c: the simpler drop. An archive folder per item and time (no prefix matching); five steps, each
# verified; a kill (SIGKILL by tests/drop_kill.py, set by a file this test makes) after any step is
# finished by running site-drop again; re-add by mv, cp -p or a new file runs and never blocks the queue.
# Stub mode; temp AGENT_FACTORY_HOME only.
set -u
cd "$(dirname "$0")/.."
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
H="$AGENT_FACTORY_HOME"
export FACTORY_STUB=1
unset FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
bin/factory-install >/dev/null; bin/site-new test >/dev/null; S="$H/sites/test"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
held() { item "$1"; FACTORY_STUB_CHECKER=fail bin/site-run test "$S/inbox/$1.md" >/dev/null 2>&1; git -C "$S/repo" rev-parse -q --verify "refs/factory/$1" >/dev/null; }
kill_after() { echo "$2" > "$H/kill-after"; ( python3 -I tests/drop_kill.py test "$1" ) >/dev/null 2>&1; rc=$?; rm -f "$H/kill-after"; [ $rc = 137 ]; }
json() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(d$2)" "$1"; }
folder() { echo "$S/$(json "$S/drops/$1.drop.json" "['folder']")"; }
sha() { git -C "$S/repo" rev-parse "refs/factory/$1"; }

# ---- 1. foo-bar killed half-way (after step 2), then foo
held foo-bar; held foo; ok "two items with refs: foo-bar, foo" $?
SB="$(sha foo-bar)"; SF="$(sha foo)"
kill_after foo-bar 2; ok "foo-bar killed after step 2" $?
[ "$(json "$S/drops/foo-bar.drop.json" "['state']")" = dropping ] && git -C "$S/repo" rev-parse -q --verify refs/factory/foo-bar >/dev/null; ok "foo-bar: sidecar dropping, ref still there" $?
bin/site-drop test foo >/dev/null 2>&1; ok "drop foo" $?
DF="$(folder foo)"; DB="$(folder foo-bar)"
[ "$DF" != "$DB" ] && [ "$(dirname "$DF")" = "$S/archive/dropped/foo" ] && [ "$(dirname "$DB")" = "$S/archive/dropped/foo-bar" ]; ok "each item has its own folder archive/dropped/<item>/<time>" $?
git bundle list-heads "$DF/item.bundle" | grep -q "^$SF refs/factory/foo$" && ls "$DF"/runs/foo-2*.md >/dev/null 2>&1 && ! ls "$DF"/runs/foo-bar* >/dev/null 2>&1; ok "foo's bundle and files are in foo's folder, none of foo-bar's" $?
ls "$S/runs"/foo-bar-2*.md >/dev/null 2>&1 && [ -z "$(ls "$DB"/runs 2>/dev/null)" ]; ok "foo-bar's files were not touched by dropping foo" $?
bin/site-drop test foo-bar >/dev/null 2>&1; ok "rerun foo-bar finishes" $?
[ "$(folder foo-bar)" = "$DB" ] && git bundle list-heads "$DB/item.bundle" | grep -q "^$SB refs/factory/foo-bar$" && ls "$DB"/runs/foo-bar-2*.md >/dev/null 2>&1 && [ ! -e "$S/runs/foo-bar-2"*.md ] 2>/dev/null; ok "foo-bar finished in its own folder, bundle has its ref and sha" $?
! git -C "$S/repo" rev-parse -q --verify refs/factory/foo-bar >/dev/null && ! git -C "$S/repo" rev-parse -q --verify refs/factory/foo >/dev/null; ok "both refs gone after both were bundled" $?
[ "$(json "$S/drops/foo.drop.json" "['item']")" = foo ] && [ "$(json "$S/drops/foo-bar.drop.json" "['item']")" = foo-bar ] && [ "$(json "$S/drops/foo-bar.drop.json" "['state']")" = dropped ]; ok "sidecars name the right items" $?

# ---- 2. kill after each step 1-5 (and after the first move), rerun: ends dropped, nothing lost
for n in 1 2 3 4 5 move; do
  it="k$n"; held "$it"; T="$(sha "$it")"; mkdir -p "$S/work/$it"; echo x > "$S/work/$it/f"
  n_before=$(find "$S/runs" -name "$it-*" | wc -l | tr -d ' ')
  kill_after "$it" "$n"; ok "kill after step $n" $?
  bin/site-drop test "$it" >/dev/null 2>&1; rc=$?
  if [ "$n" = 5 ]; then [ $rc = 1 ]; else [ $rc = 0 ]; fi; ok "rerun after $n: exit as expected" $?
  D="$(folder "$it")"
  [ "$(json "$S/drops/$it.drop.json" "['state']")" = dropped ] && ! git -C "$S/repo" rev-parse -q --verify "refs/factory/$it" >/dev/null; ok "after $n: dropped, ref gone" $?
  git bundle verify "$D/item.bundle" >/dev/null 2>&1 && git bundle list-heads "$D/item.bundle" | grep -q "^$T refs/factory/$it$"; ok "after $n: the ref's sha is recoverable from its bundle" $?
  [ "$(find "$D/runs" -type f | wc -l | tr -d ' ')" = "$n_before" ] && [ -z "$(find "$S/runs" -name "$it-*")" ] && [ -d "$D/work-clone" ] && ls "$D"/item/*"$it.md" >/dev/null 2>&1; ok "after $n: every file is in the archive, none left behind" $?
  python3 -I -c "
import json,os,sys
d=json.load(open('$S/drops/$it.drop.json'))
assert d['moved'] and all(os.path.lexists('$D/'+m) for m in d['moved']), d" ; ok "after $n: sidecar's moved list matches the archive" $?
done

# ---- 3. re-add: mv, cp -p, a new file; and a refused file never blocks the queue
mkdir -p "$H/keep"
re_add() { # <how> <item>: drop a fresh item, then put its file back the given way
  held "$2"; cp -p "$S/inbox/taken/$2.md" "$H/keep/$2.md" 2>/dev/null || cp -p "$S/inbox/$2.md" "$H/keep/$2.md"
  bin/site-drop test "$2" >/dev/null 2>&1
}
re_add mv ra1; mv "$H/keep/ra1.md" "$S/inbox/ra1.md"
re_add cp ra2; cp -p "$H/keep/ra2.md" "$S/inbox/ra2.md"
re_add new ra3; item ra3
item ra4; kill_after ra4 3; ok "ra4 is stuck in dropping" $?
cp -p "$H/keep/ra1.md" "$S/inbox/ra4.md" 2>/dev/null || sed 's/^# .*/# ra4 again/' tests/fixtures/item-clear.md > "$S/inbox/ra4.md"
touch -t 200001010000 "$S/inbox/ra4.md"; cp "$S/inbox/ra4.md" "$S/inbox/bad name.md"; touch -t 200001010000 "$S/inbox/bad name.md"
for i in 1 2 3; do bin/site-run test >"$H/r$i" 2>"$H/e$i"; ok "run $i of the queue" $?; done
for k in ra1 ra2 ra3; do ls "$S/runs/$k"-2*.md >/dev/null 2>&1 && grep -q '"reason": "readded"' "$H/events/test.jsonl"; ok "$k re-added: ran" $?; done
grep -q '"item": "ra1".*"reason": "readded"' "$H/events/test.jsonl"; ok "a readded event was written for ra1" $?
grep -q "skipping ra4.md" "$H/e1" && [ -f "$S/inbox/ra4.md" ]; ok "ra4 (drop unfinished) refused with a note, file left" $?
L="$H/log"; : > "$L"  # full output of the two checks that flaked once; shown on FAIL
{ echo "--- site-run test ra4"; bin/site-run test ra4; echo "rc=$?"; } >"$H/r5" 2>&1; cat "$H/r5" >> "$L"
grep -q "rc=[1-9]" "$H/r5" && grep -q "site-drop test ra4" "$H/r5"; ok "refusal names the command to finish the drop" $?
{ echo "--- drop ra1 then run ra1"; bin/site-drop test ra1; bin/site-run test ra1; echo "rc=$?"; } >"$H/r6" 2>&1; cat "$H/r6" >> "$L"
grep -q "rc=[1-9]" "$H/r6" && grep -q "was dropped" "$H/r6"; ok "a dropped item with no file in inbox/ is refused" $?

# ---- 4. a new inbox file during a stopped drop is never archived or in the way
item rb; kill_after rb 3; ok "never-run rb killed after step 3" $?
sed 's/^# .*/# rb again/' tests/fixtures/item-clear.md > "$S/inbox/rb.md"; N="$(cat "$S/inbox/rb.md")"
bin/site-drop test rb >"$H/r7" 2>&1; ok "(a) rerun finishes although a new rb.md is in inbox/" $?
[ "$(json "$S/drops/rb.drop.json" "['state']")" = dropped ] && [ "$(cat "$S/inbox/rb.md")" = "$N" ] && [ -f "$(folder rb)/item/inbox-rb.md" ]; ok "(a) the new file stays; the old one is in the archive" $?
held rc; kill_after rc 1; ok "ran item rc killed after step 1" $?
sed 's/^# .*/# rc again/' tests/fixtures/item-clear.md > "$S/inbox/rc.md"; N="$(cat "$S/inbox/rc.md")"
bin/site-drop test rc >"$H/r8" 2>&1; ok "(b) rerun finishes" $?
[ "$(cat "$S/inbox/rc.md")" = "$N" ] && [ ! -e "$(folder rc)/item/inbox-rc.md" ] && [ -f "$(folder rc)/item/inbox-taken-rc.md" ]; ok "(b) the person's new file was not archived" $?

# ---- 5. a second drop of the same item keeps the first sidecar
held sd; bin/site-drop test sd >/dev/null 2>&1; F1="$(folder sd)"
item sd; bin/site-run test >/dev/null 2>&1; bin/site-drop test sd >/dev/null 2>&1; F2="$(folder sd)"
[ "$F1" != "$F2" ] && [ "$(json "$F1/drop.json" "['folder']")" = "${F1#$S/}" ] && [ "$(json "$S/drops/sd.drop.json" "['folder']")" = "${F2#$S/}" ]; ok "both drops' sidecars kept (the first in its own folder)" $?

# ---- 6. take() never overwrites inbox/taken/<name>
item tk; mkdir -p "$S/inbox/taken"; echo orig > "$S/inbox/taken/tk.md"; touch -t 200001010000 "$S/inbox/tk.md"; item tk2
bin/site-run test "$S/inbox/tk.md" >"$H/r9" 2>&1; rc=$?
[ $rc != 0 ] && [ "$(cat "$S/inbox/taken/tk.md")" = orig ] && [ -f "$S/inbox/tk.md" ]; ok "run of a file whose inbox/taken/ name exists refuses; nothing overwritten" $?
for i in 1 2 3 4; do bin/site-run test >>"$H/r10" 2>&1; done; ls "$S/runs"/tk2-2*.md >/dev/null 2>&1 && grep -q "skipping tk.md" "$H/r10"; ok "the queue skips it and runs the next item" $?
[ $fail = 0 ] || { echo "---- log"; cat "$L" "$H/r7" "$H/r9" "$H/r10"; ls -R "$S/inbox" "$S/drops"; }
exit $fail
