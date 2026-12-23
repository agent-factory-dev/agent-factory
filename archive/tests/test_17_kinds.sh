#!/usr/bin/env bash
# Item 17: a recipe's kind and its Checks reach the item check, the builder and the checker. Stub and fake-claude
# only; temp AGENT_FACTORY_HOME. The live parts (wasted attempts, a kind's Check sending work back) are real
# runs, recorded in docs/proof-milestone-1.md.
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
bin/site-new "$A" >/dev/null; approve_new "$A"; bin/factory-install >/dev/null; bin/factory-install --area "$A" >/dev/null
S="$A/.factory"
RF="$H/recipe.work"  # the site file is edited here, then committed and approved on the trusted main
cat > "$RF" <<'R'
---
site: test
version: 1
words:
  item: story
---

## Kinds of work
### Small text change
- For: a small edit to a text file.
- Checks: ZEBRA-CHECK nothing else in the repo changed.

## Extra rules
- Change only files the issue names. QUOKKA-RULE
R
put_site_file "$A" "$RF"
item() { printf '# T\n%s\n\n## Done when\n- [ ] The line `Hello` is the last line of README.md.\n- [ ] Nothing else changed in the repo.\n' "$1"; }

# ---- both prompts carry the kind's Check (checker_prompt is what the stub and the real checker both call)
python3 -I - "$ROOT" "$RF" <<'PY'; ok "kind + Checks verbatim in build_prompt and checker_prompt; Extra rules and diff in the checker's; real_* use them" $?
import importlib.machinery, importlib.util, sys
root, rpath = sys.argv[1:]
k = importlib.util.module_from_spec(s := importlib.util.spec_from_file_location("k", root + "/lib/kinds.py")); s.loader.exec_module(k)
r = importlib.util.module_from_spec(s := importlib.util.spec_from_file_location("r", root + "/lib/recipe.py")); s.loader.exec_module(r)
recipe = r.load(open(rpath).read())
b = k.build_prompt("x", "item text", recipe, "/w", "item-x", "", "Small text change")
c = k.checker_prompt("x", "item text", recipe, "Small text change", "DIFFTEXT")
for p in (b, c):
    assert "Small text change" in p and "ZEBRA-CHECK nothing else in the repo changed." in p, p
assert "QUOKKA-RULE" in c and c.index("item text") < c.index("ZEBRA-CHECK") < c.index("QUOKKA-RULE") < c.index("DIFFTEXT"), c
assert "=== KIND OF WORK" not in k.build_prompt("x", "i", recipe, "/w", "b", "", "")  # no kind: no block
assert "=== KIND OF WORK" in b
loader = importlib.machinery.SourceFileLoader("site_run", root + "/bin/site-run")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("site_run", loader)); loader.exec_module(m)
seen = []
m.claude_session = lambda site_dir, site, role, prompt, cwd, extra: (seen.append((role, prompt)), ("ok", 1))[1]
m.real_builder("/s", "test", "x", "item text", recipe, "/w", "item-x", "", "Small text change")
m.real_checker("/s", "test", "x", "item text", recipe, "Small text change", "DIFFTEXT", "/w")
assert [r for r, _ in seen] == ["builder", "checker"] and all("ZEBRA-CHECK" in p for _, p in seen), seen
assert "QUOKKA-RULE" in seen[1][1]
PY

# ---- the checker never passes a command's line without proof (pilot #299 -r3: "the finisher should confirm", then PASS)
python3 -I - "$ROOT" "$RF" <<'PY'; ok "the checker's prompt says what the factory ran (keeps_working) and that a command's line without proof is a SEND BACK" $?
import importlib.util, sys, types
root, rpath = sys.argv[1:]
k = importlib.util.module_from_spec(s := importlib.util.spec_from_file_location("k", root + "/lib/kinds.py")); s.loader.exec_module(k)
r = importlib.util.module_from_spec(s := importlib.util.spec_from_file_location("r", root + "/lib/recipe.py")); s.loader.exec_module(r)
recipe = r.load(open(rpath).read())
c = k.checker_prompt("x", "item text", recipe, "Small text change", "DIFFTEXT")
assert "=== PROOF ===" in c and c.index("=== PROOF ===") < c.index("DIFFTEXT") and "You cannot run commands" in c, c
assert "NOT met" in c and "SEND BACK and name the command" in c and "Never pass a line on the hope" in c, c
ran = ["uv run --frozen --no-sync pytest", "uv run --frozen --no-sync ruff check ."]
kept = k.proof_block(types.SimpleNamespace(keeps_working=ran))
assert all(f"  - `{x}`" in kept for x in ran) and "every one passed" in kept, kept
none = k.proof_block(types.SimpleNamespace(keeps_working=[]))
assert "ran no command on this commit" in none and "  - `" not in none, none
assert "=== PROOF ===" in k.stage_prompt("x", "i", recipe, "Small text change", types.SimpleNamespace(name="s", after="checking-work", checks="c"), "D")
PY
grep -q "Never pass a line on the hope" agents/checker.md; ok "agents/checker.md: no command's line passes without proof" $?

# ---- item check: strict kind
IC() { bin/item-check "$A" "$1" >"$H/o" 2>&1; echo $?; }
side() { python3 -I -c "import json,re,sys; m=re.search(r'Record: (\\S+)\.md', open('$H/o').read()); print(json.load(open(m.group(1)+'.json'))['kind'])"; }
item "" > "$H/no-kind.md"; item "Kind: Small text change" > "$H/named.md"; item "Kind: Big rewrite" > "$H/unknown.md"
[ "$(IC "$H/no-kind.md")" = 0 ] && [ "$(side no-kind)" = "Small text change" ]; ok "no Kind line: a kind is picked and recorded in the sidecar" $?
[ "$(IC "$H/named.md")" = 0 ] && [ "$(side named)" = "Small text change" ]; ok "Kind line naming a recipe kind: recorded" $?
[ "$(IC "$H/unknown.md")" = 1 ]; ok "unknown Kind: held" $?
grep -q "does not have" "$H/o" && grep -q "Which kind of work" "$H/o"; ok "unknown Kind: asks which kind of work" $?
grep -q "held reason: unclear" "$S"/checks/unknown-check-*.md && [ "$(side unknown)" = "" ]; ok "unknown Kind: held reason unclear, sidecar kind empty" $?
grep -q '"reason": "unclear"' "$H/events/$(cat "$A/.factory/id").jsonl"; ok "unknown Kind: held event reason unclear" $?
# two kinds, item matches neither by name: held unclear
python3 -I - "$RF" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read().replace("## Extra rules", "### Big rewrite\n- For: x.\n- Checks: y.\n\n## Extra rules")
open(p, "w").write(t)
PY
put_site_file "$A" "$RF"
[ "$(IC "$H/no-kind.md")" = 1 ] && grep -q "Which kind of work" "$H/o"; ok "several kinds, none picked: held unclear" $?

# ---- two item checks in the same second never share a record
mkdir -p "$S/checks"; mv "$S/checks" "$(mktemp -d "$H/old.XXXXXX")/"
item "" > "$H/same.md"; for i in 1 2 3; do bin/item-check "$A" "$H/same.md" >/dev/null 2>&1 & done; wait
[ "$(ls "$S"/checks/same-check-*.md | wc -l | tr -d ' ')" = 3 ] && [ "$(ls "$S"/checks/same-check-*.json | wc -l | tr -d ' ')" = 3 ]; ok "three item checks at once: three records, three sidecars" $?

# ---- the item check's answer is parsed strictly (fake claude)
mkdir -p "$H/fakebin"
fake() { cat > "$H/fakebin/claude" <<FAKE
#!/usr/bin/env bash
[ "\${1:-}" = "--version" ] && { echo "2.1.341 (Claude Code)"; exit 0; }
printf '%s\n' "\$@" > "$H/argv"
echo '{"type":"result","subtype":"success","is_error":false,"result":$1,"usage":{"input_tokens":1,"output_tokens":1}}'
FAKE
chmod +x "$H/fakebin/claude"; }
FC() { FACTORY_CLAUDE="$H/fakebin/claude" bin/item-check "$A" "$H/no-kind.md" >"$H/o" 2>&1; echo $?; }
fake '"ok\n{\"questions\": [], \"kind\": \"Small text change\"}"'; [ "$(FC)" = 0 ] && [ "$(side no-kind)" = "Small text change" ]; ok "real path: picked kind recorded" $?
grep -q "ZEBRA" "$H/argv" 2>/dev/null || grep -q "KINDS OF WORK" "$H/argv"; ok "item-check prompt lists the recipe's kinds" $?
fake '"ok\n{\"questions\": [], \"kind\": \"Made up\"}"'; [ "$(FC)" = 1 ]; ok "real path: a kind not in the recipe is held" $?
fake '"ok\n{\"questions\": [], \"kind\": 5}"'; [ "$(FC)" = 4 ]; ok "real path: a non-string kind is unreadable (exit 4)" $?
fake '"ok\n{\"questions\": []}"'; [ "$(FC)" = 1 ]; ok "real path: no kind given: held unclear" $?
grep -q "nothing else changed" bin/item-check && ! grep -q '"nothing else changed")' bin/item-check; ok "item-check prompt no longer uses 'nothing else changed' as uncheckable" $?

# ---- stub run: the kind is in the run's sidecar and record
python3 -I - "$RF" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read().replace("### Big rewrite\n- For: x.\n- Checks: y.\n\n", "")
open(p, "w").write(t)
PY
put_site_file "$A" "$RF"
cp "$H/named.md" "$S/inbox/named.md"
bin/site-run "$A" >"$H/o" 2>&1; ok "stub run of an item with a kind: exit 0" $?
python3 -I -c "import json,glob; d=json.load(open(glob.glob('$S/items/named/runs/named-2*.json')[0])); assert d['kind']=='Small text change', d"; ok "run sidecar has the kind" $?
grep -q "kind of work: Small text change" "$S"/items/named/runs/named-2*.md; ok "run record shows the kind" $?
cp "$H/unknown.md" "$S/inbox/unknown2.md"
bin/site-run "$A" >"$H/o" 2>&1; [ $? = 1 ]; ok "stub run of an unknown Kind: held, nothing built" $?
! git -C "$S/repo" log --oneline main | grep -q unknown2; ok "held item not merged" $?

# ---- fail closed: no kind, or a kind the recipe lost, never reaches the builder or checker
cp "$RF" "$H/recipe.good"
python3 -I - "$RF" <<'PY'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"## Kinds of work.*?(?=## Extra rules)", "", t, flags=re.DOTALL))
PY
put_site_file "$A" "$RF" 2>/dev/null; [ $? != 0 ]; ok "site-approve never approves a recipe with no kinds" $?
approved_before "$A"  # as an older plugin may have approved it: every reader must still refuse
python3 -I bin/recipe-check "$A" >"$H/o" 2>&1; [ $? != 0 ] && grep -q "no kinds of work" "$H/o"; ok "recipe-check refuses a recipe with no kinds" $?
[ "$(IC "$H/no-kind.md")" = 1 ] && grep -q "no kinds of work" "$H/o"; ok "item-check holds an item when the recipe has no kinds" $?
[ "$(IC "$H/named.md")" = 1 ]; ok "a Kind line is not ignored when the recipe has no kinds" $?
cp "$H/named.md" "$S/inbox/nokinds.md"
bin/site-run "$A" >"$H/o" 2>&1; [ $? = 2 ] && [ -f "$S/inbox/nokinds.md" ]; ok "site-run refuses (exit 2) a recipe with no kinds; the item stays in inbox" $?
rm -f "$S/inbox/nokinds.md"
! git -C "$S/repo" log --oneline main | grep -q nokinds; ok "no-kinds item not merged" $?
cp "$H/recipe.good" "$RF"; put_site_file "$A" "$RF"
# the site file is committed AND approved anew between the item check and the run: site-run read it once and hands those same bytes
# (--stdin) to the item check, so the run keeps using what it read: the item is checked and built under the old kind, never a mix
W="$H/wrapped"; mkdir -p "$W"; for d in agents bin config core finish lib sites skills templates; do cp -R "$d" "$W/" 2>/dev/null; done
mv "$W/bin/item-check" "$W/bin/item-check.real"
cat > "$W/bin/item-check" <<WRAP
#!/usr/bin/env python3
import subprocess, sys, re
subprocess.run(["bash", "-c", 'cd "$ROOT" && . tests/site-file.sh && sed_site_file "$A" "s/### Small text change/### Renamed kind/"'], check=True)
r = subprocess.run([sys.executable, "-I", "$W/bin/item-check.real", *sys.argv[1:]])
sys.exit(r.returncode)
WRAP
chmod +x "$W/bin/item-check"
cp "$H/no-kind.md" "$S/inbox/changed.md"
python3 -I "$W/bin/site-run" "$A" >"$H/o" 2>&1; [ $? = 0 ]; ok "site file changed under site-run: the run keeps the bytes it read first (done, exit 0)" $?
git -C "$S/repo" cat-file blob main:factory.md | grep -q "### Renamed kind" && ! grep -q "unclear" "$H/o"; ok "...the change really landed on the trusted main, and nothing was held unclear" $?
python3 -I -c "import json,glob; d=json.load(open(sorted(glob.glob('$S/items/changed/runs/changed-2*.json'))[-1])); assert d['kind']=='Small text change', d"; ok "...the item's kind is the one from the bytes the run read" $?
git -C "$S/repo" log --oneline main | grep -q changed; ok "...and it merged under them" $?
cp "$H/recipe.good" "$RF"; put_site_file "$A" "$RF"
exit $fail
