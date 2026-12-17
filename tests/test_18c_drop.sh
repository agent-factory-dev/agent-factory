#!/usr/bin/env bash
# Item 18c, on item 21's item home: the simple drop. The whole items/<item>/ becomes archive/dropped/<item>/<time>/;
# six steps, each verified; a kill (SIGKILL by tests/drop_kill.py, set by a file this test makes) after any step,
# or after the first move, is finished by running site-drop again, in the same folder, with nothing lost; inbox/
# is never touched (a person's new file of the same name stays and later runs as a new id).
# Stub mode; temp AGENT_FACTORY_HOME only.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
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
A="$H/areas/test"; mkdir -p "$A"; printf "# test\n" > "$A/README.md"
bin/factory-install >/dev/null; . tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; S="$A/.factory"
sed_site_file "$A" 's/items_per_day: 5/items_per_day: 100/'
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
held() { item "$1"; FACTORY_STUB_CHECKER=fail bin/site-run "$A" "$S/inbox/$1.md" >/dev/null 2>&1; git -C "$S/repo" rev-parse -q --verify "refs/factory/$1" >/dev/null; }
kill_after() { echo "$2" > "$H/kill-after"; ( python3 -I tests/drop_kill.py "$A" "$1" ) >/dev/null 2>&1; rc=$?; rm -f "$H/kill-after"; [ $rc = 137 ]; }
json() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(d$2)" "$1"; }
sha() { git -C "$S/repo" rev-parse "refs/factory/$1"; }
files() { (cd "$1" && find . -type f ! -name drop.json ! -name item.bundle ! -name '.*' | sort); }

# ---- 1. foo-bar killed half-way (after step 2), then foo: exact folders, never a prefix match
held foo-bar; held foo; ok "two items with refs: foo-bar, foo" $?
SB="$(sha foo-bar)"; SF="$(sha foo)"
kill_after foo-bar 2; ok "foo-bar killed after step 2" $?
[ "$(json "$S/items/foo-bar/drop.json" "['state']")" = dropping ] && git -C "$S/repo" rev-parse -q --verify refs/factory/foo-bar >/dev/null; ok "foo-bar: drop.json dropping, ref still there" $?
bin/site-drop "$A" foo >/dev/null 2>&1; ok "drop foo" $?
DF="$(ls -d "$S"/archive/dropped/foo/*)"
git bundle list-heads "$DF/item.bundle" | grep -q "^$SF refs/factory/foo$" && ls "$DF"/runs/foo-2*.md >/dev/null 2>&1 && ! ls "$DF"/runs/foo-bar* >/dev/null 2>&1; ok "foo's bundle and files are in foo's folder, none of foo-bar's" $?
[ -d "$S/items/foo-bar" ] && [ ! -e "$S/archive/dropped/foo-bar" ]; ok "foo-bar was not touched by dropping foo" $?
bin/site-drop "$A" foo-bar >/dev/null 2>&1; ok "rerun foo-bar finishes" $?
DB="$(ls -d "$S"/archive/dropped/foo-bar/*)"
git bundle list-heads "$DB/item.bundle" | grep -q "^$SB refs/factory/foo-bar$" && ! git -C "$S/repo" rev-parse -q --verify refs/factory/foo-bar >/dev/null; ok "foo-bar finished in its own folder; bundle has its ref and sha; ref gone" $?

# ---- 2. kill after each step 1-6 (and after the first move), rerun: ends dropped, nothing lost, inbox untouched
for n in 1 2 3 4 5 6 move; do
  it="k$n"; held "$it"; T="$(sha "$it")"; mkdir -p "$S/work/$it"; echo x > "$S/work/$it/f"
  before="$(files "$S/items/$it")"; item "$it"; N="$(cat "$S/inbox/$it.md")"  # a person's new file of the same name
  kill_after "$it" "$n"; ok "kill after step $n" $?
  bin/site-drop "$A" "$it" >/dev/null 2>&1; rc=$?
  if [ "$n" = 6 ]; then [ $rc = 1 ]; else [ $rc = 0 ]; fi; ok "rerun after $n: exit as expected (after 6: already dropped)" $?
  D="$(ls -d "$S"/archive/dropped/"$it"/*)"
  [ "$(json "$D/drop.json" "['state']")" = dropped ] && [ ! -e "$S/items/$it" ] && ! git -C "$S/repo" rev-parse -q --verify "refs/factory/$it" >/dev/null; ok "after $n: dropped, home gone, ref gone" $?
  git bundle verify "$D/item.bundle" >/dev/null 2>&1 && git bundle list-heads "$D/item.bundle" | grep -q "^$T refs/factory/$it$"; ok "after $n: the ref's sha is recoverable from its bundle" $?
  [ "$(files "$D" | grep -v '^./work-clone/')" = "$before" ] && [ -f "$D/work-clone/f" ]; ok "after $n: every file of the home is in the archive, plus the work clone" $?
  [ "$(cat "$S/inbox/$it.md")" = "$N" ]; ok "after $n: the person's inbox file was not touched" $?
done
for i in $(seq 8); do bin/site-run "$A" >/dev/null 2>&1; done
ls "$S/items" | grep -q "^k1-2$" && [ -z "$(ls "$S/inbox")" ]; ok "the inbox files of dropped names ran as new ids (k1-2, ...)" $?

# ---- 3. a second drop of the same name keeps the first archive
held sd; bin/site-drop "$A" sd >/dev/null 2>&1; item sd; bin/site-run "$A" >/dev/null 2>&1; bin/site-drop "$A" sd-2 >/dev/null 2>&1
[ -f "$(ls -d "$S"/archive/dropped/sd/*)/drop.json" ] && [ -f "$(ls -d "$S"/archive/dropped/sd-2/*)/drop.json" ]; ok "both drops' archives and drop.json kept" $?
exit $fail
