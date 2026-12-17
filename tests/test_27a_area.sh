#!/usr/bin/env bash
# Item 27a: the area's state lives in <area>/.factory. Temp areas only (under a temp folder); stub runs, no Claude.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-27a.XXXXXX")" && pwd -P)" || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${T:?}"' EXIT
export AGENT_FACTORY_HOME="$T/home" FACTORY_STUB=1
unset FACTORY_STUB_CHECKER
if ! tests/make-stub-claude.sh "$T/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$T/claude-stub"
bin/factory-install >/dev/null || { echo "FAIL factory-install into the temp home"; exit 1; }
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { git -c user.name=t -c user.email=t@t -c commit.gpgsign=false "$@"; }
mkarea() { mkdir -p "$1" && G -C "$1" init -q -b main && printf '# %s\n' "$(basename "$1")" > "$1/README.md" && sed "s/{{site}}/$(basename "$1")/" templates/factory.md > "$1/factory.md" && G -C "$1" add README.md factory.md && G -C "$1" commit -qm first; }
snap() { (cd "$1" && find . -print0 | LC_ALL=C sort -z | xargs -0 -n 50 shasum -a 256 2>/dev/null; find . | LC_ALL=C sort) | shasum -a 256; }

A="$T/areas/work"; B="$T/areas/side"; mkarea "$A"; mkarea "$B"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; ok "site-new <area> exits 0" $?; approve_new "$A"
bin/site-new "$B" >/dev/null; ok "site-new on a second area exits 0" $?; approve_new "$B"
for d in id path config items inbox locks work shell shell/tmp archive repo; do
  [ -e "$A/.factory/$d" ] || { echo "missing .factory/$d"; false; }
done; ok "the area's .factory has id, path, config/, items/, inbox/, locks/, work/, shell/tmp, archive/, repo/" $?
[ "$(cat "$A/.factory/path")" = "$A" ] && [ "$(cat "$A/.factory/id")" != "$(cat "$B/.factory/id")" ]; ok "path is the area's real path; ids are random (two areas differ)" $?
grep -qx '/.factory/' "$A/.git/info/exclude" && [ -z "$(git -C "$A" status --porcelain)" ] && [ ! -e "$A/.gitignore" ]; ok "/.factory/ in .git/info/exclude (no .gitignore); git status is clean" $?
[ "$(git -C "$A/.factory/repo" rev-parse --is-bare-repository)" = true ] && [ "$(git -C "$A/.factory/repo" rev-parse main)" = "$(git -C "$A" rev-parse main)" ]; ok "repo/ is a bare copy of the area's main" $?
[ ! -e "$AGENT_FACTORY_HOME/sites" ]; ok "nothing is made under the factory home's sites/" $?

# ---- a full stub run in A; B unchanged byte for byte
before="$(snap "$B")"
cp tests/fixtures/item-clear.md "$A/.factory/inbox/one.md"
bin/site-run "$A" >"$T/o1" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o1"; ok "a stub item runs to done in the area (exit 0)" $rc
python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); assert d['state']=='done', d" "$A/.factory/items/one/journal.json"; ok "its journal says done" $?
git -C "$A/.factory/repo" cat-file -e main:stub-one.txt; ok "the work is on the trusted main" $?
[ -z "$(git -C "$A" status --porcelain)" ] && [ "$(git -C "$A" rev-parse main)" = "$(git -C "$A" rev-parse HEAD)" ]; ok "the area's own repo is untouched (status clean)" $?
[ "$(snap "$B")" = "$before" ]; ok "the second area is unchanged, byte for byte" $?
grep -q '"site": "work"' "$AGENT_FACTORY_HOME/events/work.jsonl"; ok "events (factory home, until 27e) are named by the area's label" $?
(cd "$A/.factory/items" && "$ROOT/bin/site-run" >"$T/o2" 2>&1); rc=$?; [ $rc = 0 ] && grep -q "nothing to run" "$T/o2"; ok "run from inside the area (no path): finds the area" $?
(cd "$T" && "$ROOT/bin/site-run" >"$T/o3" 2>&1); [ $? = 2 ] && grep -q "site-new" "$T/o3"; ok "outside any area: exit 2 with the site-new command" $?

# ---- refusal: .factory not excluded
cp "$A/.git/info/exclude" "$T/exclude.keep"; grep -vx '/.factory/' "$T/exclude.keep" > "$A/.git/info/exclude"
cp tests/fixtures/item-clear.md "$A/.factory/inbox/two.md"
bin/site-run "$A" >"$T/o4" 2>&1; rc=$?
[ $rc = 2 ] && [ "$(grep -c . "$T/o4")" = 1 ] && grep -q "not excluded.*site-new $A" "$T/o4" && [ -f "$A/.factory/inbox/two.md" ]; ok "exclude line gone: exit 2, one line naming site-new <area>, item left in inbox" $?
bin/site-new "$A" >/dev/null && grep -qx '/.factory/' "$A/.git/info/exclude"; ok "site-new puts the exclude line back" $?
printf '!/.factory/\n' >> "$A/.git/info/exclude"
bin/site-run "$A" >"$T/o5" 2>&1; [ $? = 2 ] && grep -q "does not ignore" "$T/o5"; ok "a rule that un-ignores .factory/: exit 2" $?
cp "$T/exclude.keep" "$A/.git/info/exclude"

# ---- refusal: moved area, then --rebind
A2="$T/areas/moved"; mv "$A" "$A2"
bin/site-run "$A2" >"$T/o6" 2>&1; rc=$?
[ $rc = 2 ] && [ "$(grep -c . "$T/o6")" = 1 ] && grep -q "moved or copied.*site-new --rebind $A2" "$T/o6" && [ -f "$A2/.factory/inbox/two.md" ]; ok "moved area: exit 2, one line naming site-new --rebind, nothing taken" $?
bin/site-new "$A2" >"$T/o7" 2>&1; [ $? = 2 ] && grep -q -- "--rebind" "$T/o7"; ok "plain site-new on a moved area refuses (exit 2) and names --rebind" $?
id="$(cat "$A2/.factory/id")"
bin/site-new --rebind "$A2" >/dev/null; ok "site-new --rebind exits 0" $?
[ "$(cat "$A2/.factory/path")" = "$A2" ] && [ "$(cat "$A2/.factory/id")" = "$id" ]; ok "rebind: path is the new place, the id stays" $?
[ "$(cat "$A2"/.factory/archive/rebind-*/path)" = "$A" ] && [ -f "$(echo "$A2"/.factory/archive/rebind-*/settings.json)" ]; ok "rebind: old path and settings archived (never deleted)" $?
! grep -q "$A/" "$A2/.factory/config/settings.json" && grep -q "$A2/.factory/work" "$A2/.factory/config/settings.json"; ok "rebind: settings name only the new place" $?
bin/site-run "$A2" >"$T/o8" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o8"; ok "after rebind the held-back item runs to done" $rc
C="$T/areas/copy"; cp -R "$B" "$C"
bin/site-run "$C" >"$T/o9" 2>&1; [ $? = 2 ] && grep -q "moved or copied" "$T/o9"; ok "a copied area refuses too" $?

# ---- refusal: .factory tracked in the trusted repo
D="$T/areas/tracked"; mkarea "$D"; mkdir "$D/.factory"; echo x > "$D/.factory/note"; G -C "$D" add -f .factory/note; G -C "$D" commit -qm oops
rm -rf "${D:?}/.factory"; bin/site-new "$D" >/dev/null; ok "site-new on an area whose main tracks .factory/ (the run refuses)" $?; approve_new "$D"
cp tests/fixtures/item-clear.md "$D/.factory/inbox/t.md"
bin/site-run "$D" >"$T/o10" 2>&1; [ $? = 2 ] && grep -q "tracks .factory/.*git -C $D rm -r --cached .factory.*site-new $D" "$T/o10" && [ -f "$D/.factory/inbox/t.md" ]; ok ".factory tracked: exit 2 with the fix command, item left in inbox" $?
G -C "$D" rm -rq --cached .factory && G -C "$D" commit -qm "drop .factory" && PATH="$ROOT/bin:$PATH" eval "$(sed -n 's/.*make a new one:  //p' "$T/o10")" >/dev/null \
  && bin/site-run "$D" >"$T/o10b" 2>&1 && ls "$D"/.factory/archive/repo-tracked-*/HEAD >/dev/null; ok "the printed fix works: new copy made, old kept in archive/, the item runs" $?

# ---- a plain folder (not git): seeded bare repo, no exclude needed
P="$T/areas/plain"; mkdir -p "$P"; echo hello > "$P/notes.txt"
bin/site-new "$P" >/dev/null; ok "site-new on a folder that is not a git repo" $?; approve_new "$P"
[ "$(git -C "$P/.factory/repo" show main:notes.txt)" = hello ] && ! git -C "$P/.factory/repo" ls-tree -r --name-only main | grep -q '^\.factory'; ok "its repo/ is seeded from its files, never .factory/" $?
cp tests/fixtures/item-clear.md "$P/.factory/inbox/p.md"
bin/site-run "$P" >"$T/o11" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o11"; ok "a stub item runs to done in a plain-folder area" $rc

# ---- bad use, setup lock, rerun after a kill
bin/site-new "$T/nope" >/dev/null 2>&1; [ $? = 2 ]; ok "site-new on a missing folder: exit 2" $?
bin/site-new / >/dev/null 2>&1; [ $? = 2 ]; ok "site-new on / : exit 2" $?
python3 -I - "$B/.factory/locks/.site-new.lock" "$ROOT/bin/site-new" "$B" <<'PY'; ok "a second site-new while one holds the setup lock: exit 1, nothing changed" $?
import fcntl, os, subprocess, sys
fh = open(sys.argv[1], "r+"); fcntl.flock(fh, fcntl.LOCK_EX)
r = subprocess.run([sys.executable, "-I", sys.argv[2], sys.argv[3]], capture_output=True, text=True)
assert r.returncode == 1 and "another site-new" in r.stderr, (r.returncode, r.stderr)
PY
E="$T/areas/killed"; mkarea "$E"; mkdir -p "$E/.factory"; head -c 16 /dev/urandom | xxd -p > "$E/.factory/id"  # killed right after the id
bin/site-new "$E" >/dev/null && [ "$(cat "$E/.factory/path")" = "$E" ] && [ -d "$E/.factory/repo" ]; ok "site-new after a kill part-way: finishes the setup" $?

# ---- no code reads sites/ under a factory home
! grep -rnIE '/ "sites"|"sites" /|sites_dir|/sites/' "$ROOT/bin" "$ROOT/lib" | grep -v __pycache__; ok "grep: no code reads sites/ under a factory home" $?
exit $fail
