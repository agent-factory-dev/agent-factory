#!/usr/bin/env bash
# Item 17b: one recipe parser (lib/recipe.py). recipe-check, item-check and site-run must agree on odd recipes
# (refuse <=> refuse), and a kind hidden in the front matter never reaches the checker. Stub only; temp home.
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
bin/site-new "$A" >/dev/null; bin/factory-install >/dev/null
S="$A/.factory"
item() { printf '# T\nKind: %s\n\n## Done when\n- [ ] The line `Hello` is the last line of README.md.\n' "$1"; }
FM=$'---\nsite: test\nversion: 1\n'
KIND=$'## Kinds of work\n### Good\n- Checks: be good.\n'

# name | recipe text | kind the item names | expected: refuse or accept
run_case() {  # name kind expect  (recipe text in $S/recipe.md)
  local name="$1" kind="$2" want="$3" a b id="odd-${1//[^a-z]/}"
  python3 -I bin/recipe-check "$A" >"$H/rc" 2>&1; a=$?
  item "$kind" > "$S/inbox/$id.md"
  FACTORY_STUB=1 python3 -I bin/site-run "$A" >"$H/sr" 2>&1; b=$?
  local merged=1; git -C "$S/repo" log --oneline main | grep -q "$id" && merged=0
  if [ "$want" = refuse ]; then
    [ "$a" != 0 ] && [ "$b" = 2 ] && [ "$merged" = 1 ] && [ -f "$S/inbox/$id.md" ]; ok "$name: recipe-check and site-run both refuse, nothing merged" $?
  elif [ "$want" = hold ]; then
    [ "$a" = 0 ] && [ "$b" = 1 ] && [ "$merged" = 1 ]; ok "$name: the ghost is not a kind: recipe-check passes, site-run holds, nothing merged" $?
  else
    [ "$a" = 0 ] && [ "$b" = 0 ] && [ "$merged" = 0 ]; ok "$name: recipe-check and site-run both accept, item merged" $?
  fi
  rm -f "$S/inbox/$id.md"
}

printf '%s%s---\n\n## Kinds of work\n### Real\n- Checks: real.\n' "$FM" $'## Kinds of work\n### Ghost kind\n- Checks: ghost.\n' > "$S/recipe.md"
run_case "ghost kind in the front matter" "Ghost kind" refuse
printf '%s%s---\n\n%s' "$FM" $'## Kinds of work\n### Ghost kind\n- Checks: ghost.\n' "$KIND" > "$S/recipe.md"
run_case "ghost kind in the front matter (real kind below)" "Ghost kind" refuse
printf '%s---\n\n## Kinds of work\n### Good\n- For: x\n- Checks:\n\n## Extra rules\n- r\n' "$FM" > "$S/recipe.md"
run_case "empty Checks" "Good" refuse
printf '%s---\n\n%s### Good\n- Checks: again.\n' "$FM" "$KIND" > "$S/recipe.md"
run_case "duplicate kind" "Good" refuse
printf '%s\n%s' "$FM" "$KIND" > "$S/recipe.md"
run_case "front matter never closed" "Good" refuse
printf '%s---\n\n%s' "$FM" "$KIND" | sed 's/$/\r/' > "$S/recipe.md"
run_case "CRLF line endings" "Good" accept
printf '%s---\n\n## Kinds of work  \n###   Good   \n- Checks: be good.\n' "$FM" > "$S/recipe.md"
run_case "kind heading with trailing spaces" "Good" accept

# ---- 17b send-back 1: loose parsing
OPEN=$'---\nsite: test\nversion: 1\n---\n\n'
r() { printf '%s' "$OPEN$1" > "$S/recipe.md"; }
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

# item-check on a refused recipe: held, no agent, exit 1; and kind_block/resolve treat empty Checks as unclear
printf '%s%s---\n\n%s' "$FM" $'## Kinds of work\n### Ghost kind\n- Checks: ghost.\n' "$KIND" > "$S/recipe.md"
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
