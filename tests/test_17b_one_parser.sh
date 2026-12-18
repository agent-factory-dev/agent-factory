#!/usr/bin/env bash
# Item 17b: one recipe parser (lib/recipe.py). recipe-check, item-check and site-run must agree on odd recipes
# (refuse <=> refuse), and a kind hidden in the front matter never reaches the checker. Stub only; temp home.
# Item 27b: the recipe is the site file factory.md on the trusted main (committed and approved here with
# tests/site-file.sh); the fuzz set is extended with its settings: block.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
H="$AGENT_FACTORY_HOME"
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc)"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
A="$H/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; bin/factory-install >/dev/null
S="$A/.factory"
wsf() { cat > "$H/sf.md"; put_site_file "$A" "$H/sf.md"; echo $? > "$H/wsf.rc"; }  # stdin -> factory.md on the trusted main, approved (wsf.rc: 0 if it was; a pipe runs this in a subshell)
force_approve() {  # record main's factory.md as approved without site-approve (as an approval made before 27b send-back 1 could be)
  python3 -I - "$ROOT" "$S" <<'PY'
import importlib.util, sys
def load(n):
    s = importlib.util.spec_from_file_location(n, sys.argv[1] + f"/lib/{n}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
w, sf = load("wall"), load("sitefile")
data, blob = sf.read(w, sys.argv[2])
sf.record(sys.argv[2], data, blob)
PY
}
item() { printf '# T\nKind: %s\n\n## Done when\n- [ ] The line `Hello` is the last line of README.md.\n' "$1"; }
FM=$'---\nsite: test\nversion: 1\n'
KIND=$'## Kinds of work\n### Good\n- Checks: be good.\n'

# name | recipe text | kind the item names | expected: refuse or accept
run_case() {  # name kind expect  (the site file is factory.md on the trusted main)
  local name="$1" kind="$2" want="$3" a b id="odd-${1//[^a-z]/}"
  python3 -I bin/recipe-check "$A" >"$H/rc" 2>&1; a=$?
  item "$kind" > "$S/inbox/$id.md"
  FACTORY_STUB=1 python3 -I bin/site-run "$A" >"$H/sr" 2>&1; b=$?
  local merged=1; git -C "$S/repo" log --oneline main | grep -q "$id" && merged=0
  if [ "$want" = refuse ] && [ "$(cat "$H/wsf.rc")" = 0 ]; then  # recipe.load takes it (a settings value only factory-config refuses)
    [ "$a" != 0 ] && [ "$b" = 2 ] && [ "$merged" = 1 ] && [ -f "$S/inbox/$id.md" ]; ok "$name: recipe-check and site-run both refuse, nothing merged" $?
  elif [ "$want" = refuse ]; then  # the one parser refuses it: never approved
    [ "$a" != 0 ] && [ "$b" = 1 ] && grep -q "site-file-changed\|changed since it was approved" "$H/sr" && [ "$merged" = 1 ]
    ok "$name: site-approve, recipe-check refuse; site-run holds it unapproved, nothing merged" $?
    rm -f "$S/inbox/$id.md"; force_approve; item "$kind" > "$S/inbox/$id.md"
    FACTORY_STUB=1 python3 -I bin/site-run "$A" >"$H/sr" 2>&1; b=$?
    git -C "$S/repo" log --oneline main | grep -q "$id" && merged=0
    [ "$b" = 2 ] && [ "$merged" = 1 ] && [ -f "$S/inbox/$id.md" ]; ok "$name: approved anyway (an old approval): site-run refuses, nothing merged" $?
  elif [ "$want" = hold ]; then
    [ "$a" = 0 ] && [ "$b" = 1 ] && [ "$merged" = 1 ]; ok "$name: the ghost is not a kind: recipe-check passes, site-run holds, nothing merged" $?
  else
    [ "$a" = 0 ] && [ "$b" = 0 ] && [ "$merged" = 0 ]; ok "$name: recipe-check and site-run both accept, item merged" $?
  fi
  rm -f "$S/inbox/$id.md"
}

printf '%s%s---\n\n## Kinds of work\n### Real\n- Checks: real.\n' "$FM" $'## Kinds of work\n### Ghost kind\n- Checks: ghost.\n' | wsf
run_case "ghost kind in the front matter" "Ghost kind" refuse
printf '%s%s---\n\n%s' "$FM" $'## Kinds of work\n### Ghost kind\n- Checks: ghost.\n' "$KIND" | wsf
run_case "ghost kind in the front matter (real kind below)" "Ghost kind" refuse
printf '%s---\n\n## Kinds of work\n### Good\n- For: x\n- Checks:\n\n## Extra rules\n- r\n' "$FM" | wsf
run_case "empty Checks" "Good" refuse
printf '%s---\n\n%s### Good\n- Checks: again.\n' "$FM" "$KIND" | wsf
run_case "duplicate kind" "Good" refuse
printf '%s\n%s' "$FM" "$KIND" | wsf
run_case "front matter never closed" "Good" refuse
printf '%s---\n\n%s' "$FM" "$KIND" | sed 's/$/\r/' | wsf
run_case "CRLF line endings" "Good" accept
printf '%s---\n\n## Kinds of work  \n###   Good   \n- Checks: be good.\n' "$FM" | wsf
run_case "kind heading with trailing spaces" "Good" accept

# ---- 27b-r: the file is plain ASCII; every non-ASCII character is refused alike by recipe-check, site-approve and site-run
printf '%s---\n\n## Kinds of work\n### Good\n- Checks: be good.\n### Good\xcd\x8f\n- Checks: twin.\n' "$FM" | wsf
run_case "a kind twin (U+034F)" "Good" refuse
printf '%s---\n\n## Kinds of work\n### Good\n- Checks: be g\xc3\xb3od.\n' "$FM" | wsf
run_case "an accented letter in a Checks line" "Good" refuse

# ---- 17b send-back 1: loose parsing
OPEN=$'---\nsite: test\nversion: 1\n---\n\n'
r() { printf '%s' "$OPEN$1" | wsf; }
r $'## Kinds of work\n```\n### Ghost\n- Checks:\n```\n### Good\n- Checks: be good.\n'
run_case "heading and empty Checks inside a code fence" "Ghost" hold
r $'## Kinds of work\n### Good\n- Checks: be good.\n```\n### Ghost\n- Checks: x\n'
run_case "unclosed code fence" "Good" refuse
r $'## Kinds of work\n### Good\n- Checks: be good.\n<!-- never closed\n### Ghost\n- Checks:\n'
run_case "unclosed HTML comment hides a kind" "Ghost" refuse
r $'## Kinds of work\n### Good\n- Checks: be good.\n# Top\n### Ghost\n- Checks: ghost.\n'
run_case "a level-1 heading ends the kinds section" "Ghost" hold
r $'## Kinds of work\n### Good\n- Checks: be good.\n### good\n- Checks: other.\n'
run_case "kind names that differ only in case" "Good" refuse
r $'## Kinds of work\n### Good\n- Checks: be good.\n---\nsite: x\nversion: 2\n---\n'
run_case "a second front matter block" "Good" refuse
r $'## Kinds of work\n### Good\n- Checks: ***\n'
run_case "Checks that are only punctuation" "Good" refuse
r $'## Kinds of work\n<!-- fine, closed -->\n### Good\n- Checks: be good.\n```\ncode\n```\n'
run_case "closed comment and fence are fine" "Good" accept

# ---- 27b: the settings: block (bin/factory-config reads it; recipe-check and site-run agree on every error)
st() { printf -- '---\nsite: test\nversion: 1\nsettings:\n%s---\n\n%s' "$1" "$KIND" | wsf; }
for bad in $'  colour: blue\n' $'  send_backs: 9\n' $'  send_backs: 0\n' $'  send_backs: two\n' $'  send_backs: ٢\n' \
    $'  models.checker: haiku\n' $'  models.checker: claude-haiku-9\n' $'  models.writer: opus\n' $'  models.builder: a b\n' \
    $'  finish: nowhere\n' $'  finish: export\n' $'  finish: ../finish/local-merge\n' $'  source: /tmp\n' \
    $'  stage_minutes.building: 0\n' $'  stage_minutes.building: -5\n' $'  stage_minutes.lunch: 5\n' $'  wait_hours: soon\n' \
    $'  - send_backs\n' $'  send_backs:\n' $'  Send Backs: 2\n' $'  send_backs: 2\n  send_backs: 3\n' $'  models:\n' \
    $'  models.builder: {x: 1}\n'; do
  st "$bad"; run_case "settings ${bad//$'\n'/ }" "Good" refuse
done
printf -- '---\nsite: test\nversion: 1\nsettings: 3\n---\n\n%s' "$KIND" | wsf; run_case "settings as a plain value" "Good" refuse
st $'  send_backs: 1\n  models.builder: opus\n  models.checker: sonnet\n  stage_minutes.building: 30\n  wait_hours: 2.5\n  finish: local-merge\n'
run_case "settings in range" "Good" accept
st $'  send_backs: 1  # a comment\n'; run_case "a setting with a comment" "Good" accept
[ "$(python3 -I bin/factory-config "$A" send_backs)" = 1 ]; ok "factory-config reads the approved site file's settings" $?

# ---- 24a: ## Conventions and ## Deny paths (lib/recipe.py; recipe-check and site-run agree on every one)
r $'## Conventions\n- Word: ticket = story\n\n'"$KIND"; run_case "conventions: an unknown core term" "Good" refuse
r $'## Conventions\n- Word: item = queued\n\n'"$KIND"; run_case "conventions: a word that is a core stage" "Good" refuse
r $'## Conventions\n- Word: item = a b\n\n'"$KIND"; run_case "conventions: a word with a space" "Good" refuse
r $'## Conventions\n- ticket means item\n\n'"$KIND"; run_case "conventions: a line that is neither Word nor Rule" "Good" refuse
# one rule for a word (lib/recipe.py check_word): a term may keep its own name, in any case; no other core name
r $'## Conventions\n- Word: merge = merge\n\n'"$KIND"; run_case "conventions: merge = merge (its own name)" "Good" accept
r $'## Conventions\n- Word: merge = Merge\n\n'"$KIND"; run_case "conventions: merge = Merge (its own name)" "Good" accept
r $'## Conventions\n- Word: merge = export\n\n'"$KIND"; run_case "conventions: merge = export (another action)" "Good" refuse
printf -- '%swords:\n  merge: merge\n---\n\n%s' "$FM" "$KIND" | wsf; run_case "front-matter words: merge: merge" "Good" accept
printf -- '%swords:\n  merge: queued\n---\n\n%s' "$FM" "$KIND" | wsf; run_case "front-matter words: merge: queued" "Good" refuse
printf -- '%swords:\n  item: two words\n---\n\n%s' "$FM" "$KIND" | wsf; run_case "front-matter words: two words" "Good" refuse
printf -- '%swords:\n  item: job\n---\n\n## Conventions\n- Word: run = Job\n\n%s' "$FM" "$KIND" | wsf; run_case "a word shared by front matter and Conventions" "Good" refuse
r $'## Conventions\n- Rule: x\n## Conventions\n- Rule: y\n\n'"$KIND"; run_case "conventions: two sections" "Good" refuse
for bad in '/etc' '~/x' '../up' 'a/../b' '``' '!factory.md' 'a**' 'two words' 'a,b' '[ab]'; do
  r $'## Deny paths\n- '"$bad"$'\n\n'"$KIND"; run_case "deny paths: $bad" "Good" refuse
done
r $'## Conventions\n- Word: item = ticket\n- Word: merge = ship\n- Rule: branch names start with feat/\n\n## Deny paths\n- infra/**\n- `**/*.pem`\n\n'"$KIND"
run_case "conventions and deny paths that are fine" "Good" accept
# ---- 24b: a person stage hidden by a heading at the wrong level, indented or in the wrong section is refused alike
P=$'### sign-off\n- After: checking-work\n- Role: person\n\n'
r $'# Stages\n'"$P$KIND"; run_case "stages: '# Stages' (level 1)" "Good" refuse
r $' ## Stages\n'"$P$KIND"; run_case "stages: ' ## Stages' (indented)" "Good" refuse
r "$KIND"$'\n## Extra rules\n### Stages\n'"$P"; run_case "stages: '### Stages' under Extra rules" "Good" refuse
r $'## Extra rules\n### Every kind\n- Checks: x.\n\n'"$KIND"; run_case "every kind: outside Kinds of work" "Good" refuse
r $'## Our stages\n'"$P$KIND"; run_case "stages: '## Our stages'" "Good" refuse
r $'Stages\n======\n'"$P$KIND"; run_case "stages: setext 'Stages' with =" "Good" refuse
r "$KIND"$'\n## Extra rules\nStages\n------\n'"$P"; run_case "stages: setext 'Stages' with - under Extra rules" "Good" refuse
r $'## Kinds of work\nEvery kind\n----------\n- Checks: x.\n### Good\n- Checks: be good.\n'; run_case "every kind: setext" "Good" refuse
r $'> ## Stages\n'"$P$KIND"; run_case "stages: a heading in a blockquote" "Good" refuse
r $'- ## Stages\n'"$P$KIND"; run_case "stages: a heading in a list item" "Good" refuse
r $'## Stages\n### lint\n- After: building\n- Role: agent\n- Checks: plain names.\n\n'"$KIND"; run_case "stages: an agent stage that is fine" "Good" accept
# ---- 27d: the floors (in the plugin): the site file cannot lower one, name a plugin version or set a wall key; unknown
# keys refuse. site-approve refuses each (recipe-check's check), and an old approval of one: site-run refuses too.
fm() { printf -- '---\nsite: test\nversion: 1\n%s---\n\n%s' "$1" "$KIND" | wsf; }
for bad in $'settings:\n  models.checker: haiku\n' $'settings:\n  models.checker: gpt-9\n' $'settings:\n  send_backs: 9\n' \
    $'wall:\n  - /Users\n' $'sandbox:\n  enabled: false\n' $'permissions:\n  allow: Bash\n' $'Wall: open\n' \
    $'settings:\n  wall.deny_read: none\n' $'settings:\n  sandbox.enabled: false\n' \
    $'approvals:\n  export: green\n' $'approvals:\n  export: amber\n' $'approvals:\n  site-file-change: green\n' $'approvals:\n  plugin-change: amber\n' \
    $'plugin: 0.1.0\n' $'plugin_version: 0.1.0\n' $'settings:\n  plugin.version: 0.1.0\n' \
    $'floors:\n  send_backs_max: 9\n' $'settings:\n  floors.send_backs_max: 9\n' $'colour: blue\n'; do
  fm "$bad"; run_case "floor: ${bad//$'\n'/ }" "Good" refuse
done
fm $'approvals:\n  export: red\n  site-file-change: red\n  plugin-change: red\n'; run_case "floor: red approvals stay red" "Good" accept
fm $'settings:\n  models.checker: claude-opus-9\n'; run_case "floor: a full-name opus checker" "Good" accept

# item-check on a refused recipe: held, no agent, exit 1; and kind_block/resolve treat empty Checks as unclear
printf '%s%s---\n\n%s' "$FM" $'## Kinds of work\n### Ghost kind\n- Checks: ghost.\n' "$KIND" | wsf
item "Ghost kind" > "$H/i.md"
FACTORY_STUB=1 python3 -I bin/item-check "$A" "$H/i.md" >"$H/o" 2>&1; [ $? = 1 ] && grep -q "refused" "$H/o"; ok "item-check holds an item when the recipe is refused" $?
python3 -I - "$ROOT" <<'PY'; ok "kind_block and resolve treat an empty Checks as unclear" $?
import importlib.util, sys
def load(n):
    s = importlib.util.spec_from_file_location(n, sys.argv[1] + f"/lib/{n}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
r, k = load("recipe"), load("kinds")
rec = r.load("---\nsite: t\nversion: 1\n---\n## Kinds of work\n### A\n- Checks: x\n")
bad = r.Recipe(text=rec.text, site="t", version="1", kinds={"A": r.Kind("A", "", "", "")})
assert k.kind_block(bad, "A") == "" and k.resolve(bad, "A")[0] == "" and k.resolve(bad, "A")[1]
assert k.kind_block(rec, "A") and k.resolve(rec, "A") == ("A", "")
PY
exit $fail
