#!/usr/bin/env bash
# Item 27e (tool): site-migrate moves a FAKE old site (the layout before areas) into a new area. Fake homes only;
# stub claude only; the real ~/.agent-factory is never named. The old home must be byte-for-byte unchanged.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
H="$AGENT_FACTORY_HOME"
GA="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-area.XXXXXX")" && pwd -P)"  # outside the factory home (an area may not be in it)
trap 'rm -rf "${H:?}" "${GA:?}"' EXIT
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc)"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
. tests/site-file.sh
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@localhost GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@localhost git -c core.hooksPath=/dev/null "$@"; }
bin/factory-install >/dev/null; ok "factory-install (temp home)" $?

# ---- 0. a fake old home: built by running the current tools in a scratch area, then laid out the OLD way
B="$GA/builder"; mkdir -p "$B"; printf '# test\n' > "$B/README.md"
bin/site-new "$B" >/dev/null; approve_new "$B"; pin_area "$B"
BS="$B/.factory"
cp tests/fixtures/item-clear.md "$BS/inbox/s1-done.md"
bin/site-run "$B" >/dev/null 2>&1; ok "fake old site: an item runs to done" $?
sed_site_file "$B" 's/  merge: amber/  merge: red/' 2>/dev/null || { _sfgit "$B" cat-file blob main:factory.md | sed 's/^approvals:/approvals:\n  merge: red/' > "$H/red.md"; put_site_file "$B" "$H/red.md"; }
cp tests/fixtures/item-clear.md "$BS/inbox/s5-held.md"
bin/site-run "$B" >/dev/null 2>&1; [ $? = 1 ] && grep -q needs-approval "$BS"/items/s5-held/journal.json; ok "fake old site: an item is held needs-approval" $?
OH="$H/oldhome"; OS="$OH/sites/test"; mkdir -p "$OS"
G clone -q --bare --no-local "$BS/repo" "$OS/repo"
G --git-dir="$OS/repo" fetch -q "$BS/repo" 'refs/factory/*:refs/factory/*'
# the old repo never had factory.md: a commit on main removes it (the held item's ref still descends from main)
tr_="$(G --git-dir="$OS/repo" ls-tree main | grep -v $'\tfactory.md$' | G --git-dir="$OS/repo" mktree)"
G --git-dir="$OS/repo" update-ref refs/heads/main "$(G --git-dir="$OS/repo" commit-tree "$tr_" -p main -m 'old main')"
cp -R "$BS/items" "$OS/items"; mkdir -p "$OS/inbox" "$OS/archive/dropped/gone/2026"; cp "$BS/items/s1-done/item.md" "$OS/inbox/queued.md"; echo x > "$OS/archive/dropped/gone/2026/item.md"
printf '{"kind": "log"}' > "$OS/notify.json"; chmod 600 "$OS/notify.json"
_sfgit "$B" cat-file blob main:factory.md | python3 -I -c 'import re,sys; print(re.sub(r"^settings:\n(  .*\n)*", "", sys.stdin.read(), count=1, flags=re.M), end="")' > "$OS/recipe.md"
printf '# old settings\nsend_backs: 3   # more\nmodels:\n  builder: sonnet\nstage_minutes:\n  building: 40\n' > "$OS/site.yaml"
mkdir -p "$OS/config" "$OS/locks"; echo secretish > "$OS/config/login"   # never copied
snap() { (cd "$OH" && find . | LC_ALL=C sort && find . -type f -exec shasum -a 256 {} + | LC_ALL=C sort -k2) | shasum -a 256 | cut -c1-64; }
SNAP0="$(snap)"; NFILES="$(find "$OS/items" "$OS/inbox" "$OS/archive/dropped" -type f | wc -l | tr -d ' ')"

# ---- 1. refusals, before anything is made
AREAS="$GA"; mkdir -p "$AREAS"; NA="$AREAS/test"
bin/site-migrate "$OH" nosuch "$NA" >"$H/r1" 2>&1; [ $? = 1 ] && [ ! -e "$NA" ]; ok "a missing site is refused, nothing made" $?
mkdir -p "$AREAS/full"; echo x > "$AREAS/full/f"
bin/site-migrate "$OH" test "$AREAS/full" >"$H/r2" 2>&1; [ $? = 1 ] && grep -q "not empty" "$H/r2" && [ ! -e "$AREAS/full/factory.md" ]; ok "a non-empty target is refused, untouched" $?
bin/site-migrate "$OH" test "/Library/factory-nope-$$" >"$H/r3" 2>&1; [ $? = 1 ] && grep -q "not under any folder the wall denies" "$H/r3" && [ ! -e "/Library/factory-nope-$$" ]; ok "a target outside the denied roots is refused" $?
SCR="${TEST_SCRATCH_TMP:-}"
if [ -n "$SCR" ] && [ -d "$SCR" ]; then
  bin/site-migrate "$OH" test "$SCR/factory-nope-$$" >"$H/r4" 2>&1; [ $? = 1 ] && [ ! -e "$SCR/factory-nope-$$" ]; ok "a target in the tool scratch/temp folder is refused" $?
fi
bin/site-migrate "$OH" test "$OH/inside" >"$H/r5" 2>&1; [ $? = 1 ] && [ ! -e "$OH/inside" ]; ok "a target inside the old home is refused" $?
bin/site-migrate "$OH" test >/dev/null 2>&1; [ $? = 2 ]; ok "bad use: exit 2" $?
bad_site() { # name: a site.yaml / recipe.md that must be refused with nothing made
  rm -rf "$H/bs"; mkdir -p "$H/bs/sites"; cp -R "$OS" "$H/bs/sites/test"; ( cd "$H/bs/sites/test" && eval "$2" )
  bin/site-migrate "$H/bs" test "$AREAS/bad-$1" >"$H/bad-$1" 2>&1; [ $? = 1 ] && [ ! -e "$AREAS/bad-$1" ] && ! ls -d "$AREAS"/.bad-$1.migrating-* >/dev/null 2>&1; ok "$1: refused, no area and no half-made folder" $?
}
bad_site source "echo 'source: /opt/x/y' >> site.yaml"
bad_site unknown-key "echo 'bogus: 1' >> site.yaml"
bad_site dup-key "echo 'send_backs: 2' >> site.yaml"
bad_site out-of-range "printf 'send_backs: 9\n' > site.yaml"
bad_site non-ascii-recipe "printf '\n\xc3\xa9\n' >> recipe.md"
bad_site recipe-has-settings "sed 's/^---\$/settings:\n  send_backs: 1\n---/;1s/.*/---/' recipe.md > r2 && mv r2 recipe.md"
grep -q "line " "$H/bad-non-ascii-recipe" && grep -q "U+00E9" "$H/bad-non-ascii-recipe"; ok "the non-ASCII refusal names the line and the character" $?

# ---- 2. step 1: make the area
mkdir "$AREAS/.test.migrating-dead"   # a left-over of a killed run: listed, never touched
bin/site-migrate "$OH" test "$NA" >"$H/m1" 2>&1; rc=$?; [ -n "${DEBUG:-}" ] && cat "$H/m1" >&2
[ $rc = 0 ]; ok "site-migrate makes the area (exit 0)" $?
[ -d "$AREAS/.test.migrating-dead" ] && grep -q "migrating-dead" "$H/m1"; ok "a left-over .migrating-* folder is listed and left alone" $?
ls -d "$AREAS"/.test.migrating-* | grep -vq dead; [ $? != 0 ]; ok "no staging folder of this run is left" $?
G -C "$NA" log --format=%s main | head -1 | grep -q "^27e: factory.md"; ok "factory.md is committed on main (own commit on the old main)" $?
[ -z "$(G -C "$NA" status --porcelain)" ]; ok "the area's working tree is clean" $?
G -C "$NA" remote | grep -q . ; [ $? != 0 ]; ok "no remote kept (the old home is not named in the area's git)" $?
grep -q "^  send_backs: 3$" "$NA/factory.md" && grep -q "^  models.builder: sonnet$" "$NA/factory.md" && grep -q "^  stage_minutes.building: 40$" "$NA/factory.md"; ok "factory.md has the site.yaml settings in settings: form" $?
python3 -I -c 'import re,sys; print(re.sub(r"^settings:\n(  .*\n)*", "", open(sys.argv[1]).read(), count=1, flags=re.M), end="")' "$NA/factory.md" | diff - "$OS/recipe.md" >/dev/null; ok "factory.md is the old recipe.md plus only the settings block" $?
bin/recipe-check "$NA" >"$H/rc" 2>&1; [ $? = 0 ] && grep -qx OK "$H/rc"; ok "recipe-check: OK" $?
[ ! -e "$NA/.factory/site-file.approved" ]; ok "the site file is NOT approved by the tool" $?
SHA="$(site_sha "$NA")"
grep -qF -- "site-new '$NA' --approve-site-file $SHA" "$H/m1" || grep -qF -- "site-new $NA --approve-site-file $SHA" "$H/m1"; ok "it prints the exact approve command with the sha256" $?
bin/site-migrate "$OH" test "$NA" --copy-state >"$H/c0" 2>&1; [ $? = 1 ] && grep -q "not approved yet" "$H/c0" && [ ! -e "$NA/.factory/items/s5-held" ]; ok "--copy-state before approval is refused" $?
bin/site-migrate "$OH" test "$NA" >"$H/m1b" 2>&1; [ $? = 1 ]; ok "step 1 again on the made area is refused (not empty)" $?
bin/site-new "$NA" --approve-site-file "${SHA%?}0" >/dev/null 2>&1; [ $? = 1 ] && [ ! -e "$NA/.factory/site-file.approved" ]; ok "a wrong typed hash is refused" $?
bin/site-new "$NA" --approve-site-file "$SHA" >/dev/null 2>&1 && grep -qx "sha256: $SHA" "$NA/.factory/site-file.approved"; ok "the typed hash approves it" $?
pin_area "$NA"  # the plugin copy every run loads (27d)
[ "$(bin/factory-config "$NA" send_backs)" = 3 ] && [ "$(bin/factory-config "$NA" stage_minutes.building)" = 40 ]; ok "factory-config reads the migrated settings" $?

# ---- 2b. step 2 refusals: nothing may be copied (each on a copy of the old home)
nothing_copied() { [ -z "$(find "$NA/.factory/items" "$NA/.factory/inbox" -mindepth 1 2>/dev/null)" ] && [ ! -e "$NA/.factory/archive/dropped" ]; }
[ -f "$NA/.factory/migrated-from" ] && grep -q "^site=test$" "$NA/.factory/migrated-from"; ok "step 1 wrote .factory/migrated-from (site and main sha)" $?
rm -rf "$H/oh2"; mkdir -p "$H/oh2/sites"; cp -R "$OS" "$H/oh2/sites/test"; cp -R "$OS" "$H/oh2/sites/other"
bin/site-migrate "$H/oh2" other "$NA" --copy-state >"$H/x1" 2>&1; [ $? = 1 ] && grep -q "not other" "$H/x1" && nothing_copied; ok "swapped site name: refused, nothing copied" $?
mv "$NA/.factory/migrated-from" "$H/mf.bak"
bin/site-migrate "$OH" test "$NA" --copy-state >"$H/x2" 2>&1; [ $? = 1 ] && nothing_copied; ok "no migrated-from: refused, nothing copied" $?
mv "$H/mf.bak" "$NA/.factory/migrated-from"
rm -rf "$H/oh2/sites/test/repo"; G init -q --bare "$H/oh2/sites/test/repo"
bin/site-migrate "$H/oh2" test "$NA" --copy-state >"$H/x3" 2>&1; [ $? = 1 ] && nothing_copied; ok "old repo without the recorded main: refused, nothing copied" $?
sym_case() { # name: a change to the old site (in $H/oh3/sites/test) that must be refused with nothing copied
  rm -rf "$H/oh3" "$H/outside"; mkdir -p "$H/oh3/sites" "$H/outside"; cp -R "$OS" "$H/oh3/sites/test"; cp -R "$OS/archive/dropped" "$H/outside/dropped"; cp -R "$OS/inbox" "$H/outside/inbox"
  ( cd "$H/oh3/sites/test" && eval "$2" )
  bin/site-migrate "$H/oh3" test "$NA" --copy-state >"$H/sym-$1" 2>&1; [ $? = 1 ] && grep -q "link" "$H/sym-$1" && nothing_copied; ok "$1: refused, nothing copied" $?
}
sym_case archive-link 'rm -rf archive && ln -s "$H/outside" archive'
sym_case inbox-link 'rm -rf inbox && ln -s "$H/outside/inbox" inbox'
sym_case second-item-link 'ln -s /etc/hosts items/s5-held/evil'
sym_case dropped-link 'rm -rf archive/dropped && ln -s "$H/outside/dropped" archive/dropped'
rm -rf "$H/oh4"; mkdir -p "$H/oh4/outside"; cp -R "$OH/sites" "$H/oh4/real"; ln -s "$H/oh4/real" "$H/oh4/sites"
bin/site-migrate "$H/oh4" test "$NA" --copy-state >"$H/x4" 2>&1; [ $? = 1 ] && grep -q "symbolic link" "$H/x4" && nothing_copied; ok "a symlinked <old-home>/sites is refused, nothing copied" $?

# ---- 3. step 2: copy the state
bin/site-migrate "$OH" test "$NA" --copy-state >"$H/c1" 2>&1; rc=$?
[ $rc = 0 ]; ok "--copy-state exits 0" $?
grep -q "files: old $NFILES / now in the area $NFILES" "$H/c1"; ok "count check: old $NFILES = copied $NFILES" $?
M="$(ls "$NA/.factory/archive/"migrate-test-*.txt | head -1)"; [ "$(($(wc -l < "$M") - 1))" = "$NFILES" ]; ok "the manifest lists every copied file" $?
diff -r "$OS/items" "$NA/.factory/items" >/dev/null && diff -r "$OS/inbox" "$NA/.factory/inbox" >/dev/null && diff -r "$OS/archive/dropped" "$NA/.factory/archive/dropped" >/dev/null; ok "items, inbox and dropped items are identical copies" $?
[ -d "$OS/items/s5-held" ] && [ -d "$OS/items/s1-done" ]; ok "the old items are still there (copied, not moved)" $?
grep -q "^not copied: .*config" "$H/c1" && grep -q "locks" "$H/c1"; ok "a not-copied line lists the skipped entries" $?
[ ! -e "$NA/.factory/notify.json" ] && grep -q "NOT copied" "$H/c1"; ok "notify.json is not copied by default" $?
[ ! -e "$NA/.factory/config/login" ]; ok "the old login folder is not copied" $?
[ "$(G -C "$NA/.factory/repo" rev-parse refs/factory/s5-held)" = "$(G --git-dir="$OS/repo" rev-parse refs/factory/s5-held)" ]; ok "the held item's ref is in the area's trusted repo, same commit" $?
bin/site-migrate "$OH" test "$NA" --copy-state >"$H/c2" 2>&1; [ $? = 0 ] && grep -q "0 copied this time, $NFILES already there" "$H/c2"; ok "a rerun skips what is there (identical)" $?
cp "$NA/.factory/items/s1-done/journal.json" "$H/j.bak"; echo '{}' > "$NA/.factory/items/s1-done/journal.json"
bin/site-migrate "$OH" test "$NA" --copy-state >"$H/c3" 2>&1; [ $? = 1 ] && grep -q "differs" "$H/c3" && [ "$(cat "$NA/.factory/items/s1-done/journal.json")" = '{}' ]; ok "a differing copy is refused and left as it is" $?
cp "$H/j.bak" "$NA/.factory/items/s1-done/journal.json"
bin/site-migrate "$OH" test "$NA" --copy-state --notify >"$H/c4" 2>&1; [ $? = 0 ] && cmp -s "$OS/notify.json" "$NA/.factory/notify.json"; ok "--notify copies the old notify.json" $?

# ---- 4. the held item is still held, approvable, and runs to done
bin/site-approve "$NA" s5-held >"$H/ap" 2>&1; ok "site-approve works on the migrated held item" $?
bin/site-run "$NA" s5-held >"$H/run" 2>&1; rc=$?
[ $rc = 0 ] && python3 -I -c 'import json,sys; sys.exit(json.load(open(sys.argv[1]))["state"] != "done")' "$NA/.factory/items/s5-held/journal.json"; ok "site-run takes it to done (stub claude)" $?
G -C "$NA/.factory/repo" log --oneline main | grep -q "s5-held"; ok "its work is merged on the area's trusted main" $?
bin/site-run "$NA" >/dev/null 2>&1; grep -q needs-approval "$NA/.factory/items/queued/journal.json"; ok "the area takes the queued item from the copied inbox (red merge: held needs-approval)" $?

# ---- 5. the old home is byte for byte unchanged
[ "$(snap)" = "$SNAP0" ]; ok "old home: file list and hashes unchanged" $?

# ---- 6. never the real home
! grep -qE "AGENT_FACTORY_HOME|\.agent-factory\"" bin/site-migrate; ok "site-migrate never builds the real factory home path" $?
[ $fail = 0 ] && echo "all ok" || { echo "FAILED"; exit 1; }
