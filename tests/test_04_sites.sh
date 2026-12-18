#!/usr/bin/env bash
# Item 04: site-new makes the full folder and is safe to rerun; site-check-wall prints a row per source
# and says OPEN (with what leaks) when a rule is taken away. Uses a temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "$AGENT_FACTORY_HOME"' EXIT
fail=0
# never the owner's claude: a compiled stub (the wall's "binary pinned" row needs a real executable)
cat > "$AGENT_FACTORY_HOME/claude-fake" <<'FAKE'
#!/usr/bin/env bash
echo '{"type":"result","is_error":true,"api_error":"no_credential","result":"Not logged in - Please run /login"}'; exit 1
FAKE
chmod +x "$AGENT_FACTORY_HOME/claude-fake"
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub" "$AGENT_FACTORY_HOME/claude-fake"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
A="$AGENT_FACTORY_HOME/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
S="$A/.factory"

. tests/site-file.sh
bin/site-new "$A" >/dev/null; ok "site-new exits 0" $?
FACTORY_STUB=1 bin/site-run "$A" >/dev/null 2>&1; [ $? = 2 ]; ok "site-run before the owner approves the site file: exit 2" $?
approve_new "$A"; ok "owner approves the site file" $?
bin/factory-install >/dev/null && bin/factory-install --area "$A" >/dev/null; ok "factory-install (and --area: the area's pinned copy)" $?
for p in config config/settings.json site-file.approved inbox repo/HEAD items; do
  [ -e "$S/$p" ]; ok "has $p" $?
done
[ -f "$A/factory.md" ] && [ ! -e "$S/site.yaml" ] && [ ! -e "$S/recipe.md" ]; ok "the site file is <area>/factory.md; no recipe.md or site.yaml" $?
[ "$(git -C "$S/repo" rev-list --count HEAD)" = 1 ]; ok "repo has one first commit" $?
grep -q SendMessage "$S/config/settings.json" && grep -q ListAgents "$S/config/settings.json" \
  && grep -q '"enabled": true' "$S/config/settings.json"; ok "settings: sandbox on, SendMessage and ListAgents denied" $?
grep -q "/.claude/" "$S/config/settings.json"; ok "settings deny the installer's ~/.claude" $?
grep -q '^site: test' "$A/factory.md" && [ "$(site_sha "$A")" = "$(shasum -a 256 "$A/factory.md" | cut -d' ' -f1)" ]; ok "site file copied from the template (and committed as is)" $?

# rerun is safe: edit files, rerun, nothing changes
echo "my recipe edit" >> "$A/factory.md"
[ "$(git -C "$S/repo" rev-parse --is-bare-repository)" = true ] && [ ! -e "$S/repo/.git" ]; ok "repo is bare (no working tree)" $?
_b="$(echo extra | git -C "$S/repo" hash-object -w --stdin)"; _t="$( { git -C "$S/repo" ls-tree main; printf '100644 blob %s\twork.txt\n' "$_b"; } | git -C "$S/repo" mktree)"  # keeps factory.md
_c="$(GIT_CONFIG_GLOBAL=/dev/null git -C "$S/repo" -c user.name=t -c user.email=t@t commit-tree "$_t" -p main -m second)"; git -C "$S/repo" update-ref refs/heads/main "$_c"
before="$(cd "$S" && find . -path ./repo -prune -o -type f -print | sort | xargs shasum | shasum)"
head_before="$(git -C "$S/repo" rev-parse HEAD)"
out="$(bin/site-new "$A")"; ok "second run exits 0" $?
after="$(cd "$S" && find . -path ./repo -prune -o -type f -print | sort | xargs shasum | shasum)"
[ "$before" = "$after" ]; ok "second run changed no file" $?
[ "$head_before" = "$(git -C "$S/repo" rev-parse HEAD)" ]; ok "second run kept the repo history" $?
case "$out" in *"nothing (already complete)"*) ok "second run says nothing was made" 0;; *) ok "second run says nothing was made" 1;; esac

# a missing piece is filled in, the rest untouched
rm -rf "$S/inbox"; bin/site-new "$A" >/dev/null
[ -d "$S/inbox" ] && grep -q "my recipe edit" "$A/factory.md"; ok "missing inbox refilled, recipe edit kept" $?

# a second site: since item 09 sites no longer list each other (reads outside the working
# folder are blocked instead), so the first site's settings are left alone
B="$AGENT_FACTORY_HOME/areas/other"; mkdir -p "$B"; printf '# other\n' > "$B/README.md"; bin/site-new "$B" >/dev/null
! grep -q "areas/other" "$S/config/settings.json" && grep -q blockReadsOutsideWorkingDirectories "$B/.factory/config/settings.json"; ok "sites do not list each other; each blocks reads outside its folder" $?
bin/site-new "$AGENT_FACTORY_HOME/areas/missing" >/dev/null 2>&1; [ $? = 2 ] && [ ! -e "$AGENT_FACTORY_HOME/areas/missing" ]; ok "site-new on a folder that does not exist: exit 2, nothing made" $?

# wall check: a row per source
out="$(bin/site-check-wall "$A")"; code=$?
n=0
for src in "Claude file tools reading another site" "A shell command reading another site" "CLAUDE.md" "hooks" "plugins" "Installer's settings" "memory" "Global git settings" "Shell settings"; do
  printf '%s\n' "$out" | grep -q "^| .*$src" && n=$((n+1)) || echo "FAIL missing row: $src"
done
[ "$n" = 9 ]; ok "site-check-wall prints a row for every source (9)" $?
printf '%s\n' "$out" | grep -E '^\| ' | grep -v -e '| Result |' -e '| --- |' | grep -vqE '(blocked|OPEN|not tested)' && ok "every row has a verdict" 1 || ok "every row has a verdict" 0
[ "$code" = 0 ]; ok "nothing OPEN on a fresh site" $?

# take the rules away: rows must turn OPEN and say what leaks
python3 - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["permissions"].pop("blockReadsOutsideWorkingDirectories")
d["sandbox"]["enabled"] = False
d["env"].pop("GIT_CONFIG_GLOBAL")
d["env"].pop("ZDOTDIR")
d["hooks"] = {"Stop": []}
json.dump(d, open(p, "w"))
PY
out="$(bin/site-check-wall "$A")"; code=$?
[ "$code" = 1 ]; ok "exit 1 when something is OPEN" $?
for want in "OPEN: permissions.blockReadsOutsideWorkingDirectories is not True" "OPEN: sandbox.enabled is not True" "OPEN: the site's settings define hooks" "OPEN: the site's settings do not point GIT_CONFIG_GLOBAL" "OPEN: the site's settings do not point ZDOTDIR"; do
  printf '%s\n' "$out" | grep -qF "$want"; ok "OPEN row: $want" $?
done
printf '%s\n' "$out" | grep -qF "CLAUDE_CONFIG_DIR=$S/config claude"; ok "login command printed" $?

# an older site (a working-tree repo/) is upgraded: bare, same history, old one kept (never deleted)
OA="$AGENT_FACTORY_HOME/areas/oldsite"; mkdir -p "$OA"; printf '# old\n' > "$OA/README.md"; bin/site-new "$OA" >/dev/null; approve_new "$OA"
O="$OA/.factory"; rm -rf "$O/repo"
git init -q -b main "$O/repo" && echo old > "$O/repo/f.txt" && git -C "$O/repo" add f.txt \
  && git -C "$O/repo" -c user.name=t -c user.email=t@t commit -qm "old history" \
  && git -C "$O/repo" update-ref refs/factory/x HEAD && git -C "$O/repo" tag keepme
old_head="$(git -C "$O/repo" rev-parse main)"
out="$(bin/site-new "$OA")"; ok "site-new on an older site exits 0" $?
[ "$(git -C "$O/repo" rev-parse --is-bare-repository)" = true ] && [ ! -e "$O/repo/.git" ]; ok "upgrade: repo/ is bare now" $?
[ "$(git -C "$O/repo" rev-parse main)" = "$old_head" ] && [ "$(git -C "$O/repo" rev-parse refs/factory/x)" = "$old_head" ] && git -C "$O/repo" tag -l | grep -q keepme; ok "upgrade: same history (main, refs/factory/*, tags)" $?
ls -d "$O"/repo-old-* >/dev/null 2>&1 && [ -f "$O"/repo-old-*/f.txt ]; ok "upgrade: the old repo is kept as repo-old-<date>" $?
[ -z "$(git -C "$O/repo" remote)" ] && ! grep -q '^\[remote' "$O/repo/config"; ok "upgrade: no remote left in the new repo's config" $?
python3 -I - "$PWD/lib/wall.py" "$O/repo" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("wall", sys.argv[1]); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
assert w.repo_problems(sys.argv[2]) == [], w.repo_problems(sys.argv[2])
PY
ok "upgrade: the wall's repo check accepts the new repo" $?
n1="$(ls -d "$O"/repo-old-* | wc -l)"; bin/site-new "$OA" >/dev/null; [ "$(ls -d "$O"/repo-old-* | wc -l)" = "$n1" ]; ok "upgrade: a second run keeps one old copy and changes nothing" $?

# the earlier items still pass is checked by running their tests separately
exit $fail
