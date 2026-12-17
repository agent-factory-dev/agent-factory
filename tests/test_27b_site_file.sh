#!/usr/bin/env bash
# Item 27b: the site file is <area>/factory.md as committed on the trusted main, never the working tree. Bootstrap
# needs the owner to type its sha256; a committed change holds items `site-file-changed` until site-approve --site-file.
# Stub claude only; temp home; the area path holds a space.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
GA="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-area.XXXXXX")" && pwd -P)"  # outside the factory home (an area may not be in it)
trap 'rm -rf "${AGENT_FACTORY_HOME:?}" "${GA:?}"' EXIT
H="$AGENT_FACTORY_HOME"
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc)"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub" FACTORY_STUB=1
unset FACTORY_STUB_CHECKER
. tests/site-file.sh
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
A="$H/areas/my area"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"; S="$A/.factory"
merged() { git -C "$S/repo" log --oneline main | grep -q "item-$1"; }
jget() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]] or "")' "$S/items/$1/journal.json" "$2"; }

# ---- 1. bootstrap: shown, typed, a wrong hash refused
bin/site-new "$A" >"$H/n1" 2>&1; ok "site-new on a plain folder exits 0" $?
[ -f "$A/factory.md" ] && git -C "$S/repo" cat-file -e main:factory.md; ok "the template factory.md is in the area and on the trusted main" $?
SHA="$(site_sha "$A")"
grep -qx "sha256: $SHA" "$H/n1" && grep -q -- "--approve-site-file" "$H/n1"; ok "site-new shows the file's sha256 and the command to type" $?
bin/factory-install >/dev/null
cp tests/fixtures/item-clear.md "$S/inbox/first.md"
bin/site-run "$A" >"$H/r0" 2>&1; rc=$?
[ $rc = 2 ] && grep -q "not approved yet" "$H/r0" && ! grep -q "$SHA" "$H/r0" && [ -f "$S/inbox/first.md" ]; ok "site-run before approval: exit 2, hash not given away, item left in inbox" $?
bin/site-approve "$A" --site-file >"$H/a0" 2>&1; [ $? = 1 ] && [ ! -e "$S/site-file.approved" ]; ok "site-approve --site-file cannot make the first approval" $?
bin/site-new "$A" --approve-site-file "${SHA%?}0" >"$H/n2" 2>&1; rc=$?
[ $rc = 1 ] && [ ! -e "$S/site-file.approved" ] && grep -q "nothing approved" "$H/n2"; ok "bootstrap refuses a wrong typed hash (exit 1, nothing written)" $?
bin/site-new "$A" --approve-site-file "not-a-hash" >/dev/null 2>&1; [ $? = 1 ] && [ ! -e "$S/site-file.approved" ]; ok "bootstrap refuses a non-hash" $?
bin/site-new "$A" --approve-site-file "$SHA" >/dev/null 2>&1 && grep -qx "sha256: $SHA" "$S/site-file.approved"; ok "the typed hash approves it (.factory/site-file.approved)" $?

# ---- 2. editing the working tree's factory.md has no effect on a run
printf -- '---\nsite: x\nversion: 9\napprovals:\n  merge: red\nsettings:\n  send_backs: 9\n---\n' > "$A/factory.md"
bin/site-run "$A" >"$H/r1" 2>&1; rc=$?
[ $rc = 0 ] && merged first && grep -q "recipe version: 1" "$S/items/first/runs/"first-2*.md; ok "a broken, red working-tree factory.md is ignored: the item is done under the committed file" $?
grep -q "recipe sha256: $SHA" "$S/items/first/runs/"first-2*.md; ok "the run record carries the approved file's sha256" $?
[ "$(bin/factory-config "$A" send_backs)" = 2 ]; ok "factory-config reads the committed settings, not the working tree" $?
bin/recipe-check "$A" >/dev/null 2>&1; ok "recipe-check checks the committed file (OK)" $?
bin/recipe-check --stdin "$A" < "$A/factory.md" >/dev/null 2>&1; [ $? = 1 ]; ok "recipe-check --stdin checks an edit before it is committed" $?

# ---- 3. a committed change holds every new item site-file-changed; approval clears it; the held item then runs
git -C "$S/repo" cat-file blob main:factory.md | sed 's/  send_backs: 2/  send_backs: 1/' > "$H/f2"; commit_site_file "$A" "$H/f2"
cp tests/fixtures/item-clear.md "$S/inbox/second.md"; cp tests/fixtures/item-clear.md "$S/inbox/third.md"; touch -t 202001010000 "$S/inbox/second.md"
bin/site-run "$A" >"$H/r2" 2>&1; rc=$?
[ $rc = 1 ] && [ "$(jget second state)" = held ] && [ "$(jget second held_reason)" = site-file-changed ] && ! merged second; ok "committed change: the item is held site-file-changed (exit 1), nothing built" $?
grep -q '"reason": "site-file-changed"' "$H/events/"*.jsonl 2>/dev/null || grep -rq '"reason": "site-file-changed"' "$H/events"; ok "the held event names site-file-changed" $?
grep -q "site-approve .*--site-file" "$H/r2"; ok "the held line names site-approve <area> --site-file" $?
bin/site-run "$A" >/dev/null 2>&1; [ $? = 1 ] && [ "$(jget third held_reason)" = site-file-changed ]; ok "every new item is held (the next one too)" $?
bin/factory-config "$A" send_backs >/dev/null 2>&1; [ $? = 2 ]; ok "factory-config refuses an unapproved change" $?
bin/site-new "$A" --approve-site-file "$(site_sha "$A")" >/dev/null 2>&1; [ $? = 1 ] && grep -qx "sha256: $SHA" "$S/site-file.approved"; ok "site-new cannot approve a change (only site-approve --site-file)" $?
bin/site-run "$A" second >/dev/null 2>&1; [ $? = 1 ] && [ "$(jget second held_reason)" = site-file-changed ]; ok "the held item named again before approval: held again" $?
bin/site-approve "$A" --site-file >"$H/a1" 2>&1; rc=$?
[ $rc = 0 ] && grep -q '^-  send_backs: 2' "$H/a1" && grep -q '^+  send_backs: 1' "$H/a1"; ok "site-approve --site-file shows the diff and exits 0" $?
grep -qx "sha256: $(site_sha "$A")" "$S/site-file.approved" && ls "$S/archive/"site-file-*.approved >/dev/null 2>&1; ok "the new hash is recorded; the old approval is archived" $?
grep -q "site-run .*second" "$H/a1" && grep -q "site-run .*third" "$H/a1"; ok "site-approve names the held items to run again" $?
grep -q "'$A'" "$H/a1"; ok "the area path with a space is quoted in the commands" $?
FACTORY_STUB_CHECKER=fail bin/site-run "$A" second >"$H/r3" 2>&1; rc=$?
[ $rc = 1 ] && [ "$(jget second held_reason)" = sent-back-limit ] && [ "$(grep -c 'SEND BACK' "$S/items/second/runs/"second-*.md | awk -F: '{s+=$2} END {print s}')" -ge 2 ]; ok "the held item then runs, under the new settings (send_backs 1)" $?
bin/site-run "$A" third >/dev/null 2>&1 && merged third; ok "the other held item runs to done" $?
bin/site-approve "$A" --site-file >"$H/a2" 2>&1 && grep -q "already the approved one" "$H/a2"; ok "approving an unchanged file changes nothing" $?

# ---- 4. fail closed: a pre-27b settings file, a link, no file on main
printf 'send_backs: 4\n' > "$S/site.yaml"; cp tests/fixtures/item-clear.md "$S/inbox/four.md"
bin/site-run "$A" >"$H/r4" 2>&1; [ $? = 2 ] && grep -q "site.yaml is not read any more" "$H/r4" && [ -f "$S/inbox/four.md" ]; ok "a leftover .factory/site.yaml refuses (exit 2), item left in inbox" $?
mkdir -p "$S/archive/old"; mv "$S/site.yaml" "$S/archive/old/"
ln -s README.md "$H/link"; blob="$(_sfgit "$A" hash-object -w --no-filters "$H/f2")"
tree="$( { _sfgit "$A" ls-tree main | grep -v $'\tfactory.md$'; printf '120000 blob %s\tfactory.md\n' "$(printf README.md | _sfgit "$A" hash-object -w --stdin)"; } | _sfgit "$A" mktree)"
_sfgit "$A" update-ref refs/heads/main "$(_sfgit "$A" commit-tree "$tree" -p main -m link)"
bin/site-run "$A" >"$H/r5" 2>&1; [ $? = 2 ] && grep -q "not a plain file" "$H/r5"; ok "factory.md committed as a symlink: refused (exit 2)" $?
tree="$(_sfgit "$A" ls-tree main | grep -v $'\tfactory.md$' | _sfgit "$A" mktree)"
_sfgit "$A" update-ref refs/heads/main "$(_sfgit "$A" commit-tree "$tree" -p main -m gone)"
bin/site-run "$A" >"$H/r6" 2>&1; [ $? = 2 ] && grep -q "has no factory.md" "$H/r6"; ok "no factory.md on the trusted main: refused (exit 2)" $?

# ---- 5. a git area: the template is written for the owner to commit; until approval the trusted main follows the area's main
G="$GA/git area"; mkdir -p "$G"; git -C "$G" init -q -b main; printf '# g\n' > "$G/README.md"
gq() { GIT_CONFIG_GLOBAL=/dev/null GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@l GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@l git -C "$G" "$@"; }
gq add README.md && gq commit -qm init
bin/site-new "$G" >"$H/g1" 2>&1; [ $? = 0 ] && [ -f "$G/factory.md" ] && grep -q "has no factory.md" "$H/g1"; ok "git area: site-new writes the template and says to commit it" $?
gq add factory.md && gq commit -qm "site file"
bin/site-new "$G" >"$H/g2" 2>&1 && grep -qx "sha256: $(site_sha "$G")" "$H/g2"; ok "git area: after the commit, site-new brings it to the trusted main and shows its hash" $?
approve_new "$G" && cp tests/fixtures/item-clear.md "$G/.factory/inbox/g.md" && bin/site-run "$G" >/dev/null 2>&1; ok "git area: approved, an item runs" $?
python3 -I - "$ROOT" <<'PY'; ok "core/ontology.yaml: site-file-changed is a held reason with its next command" $?
import importlib.util, sys
s = importlib.util.spec_from_file_location("o", sys.argv[1] + "/core/ontology.py"); o = importlib.util.module_from_spec(s); s.loader.exec_module(o)
O = o.load()
assert "site-file-changed" in O["held_reasons"] and O["next_commands"]["site-file-changed"] == "site-approve {area} --site-file"
PY
exit $fail
