#!/usr/bin/env bash
# Item 24b: an area's own stages (## Stages: agent or person, after building or checking-work) and every-kind Checks
# (### Every kind). Stub claude only (tests/stub_claude.py; no Claude call); temp home; the site file is factory.md on the trusted main (tests/site-file.sh).
# The steps' order and answers come from tests/stage_build.py, kills from tests/run_kill.py (test-only wrappers).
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

# ---- 1. the one parser: stages, refusals that keep the core order, every kind; prompts
python3 -I - "$ROOT" <<'PY'; ok "parser: stages in order, core order kept (refusals), every kind is no kind, prompts carry both" $?
import importlib.machinery, importlib.util, sys
root = sys.argv[1]
def load(n, p):
    loader = importlib.machinery.SourceFileLoader(n, root + p)
    s = importlib.util.spec_from_loader(n, loader); m = importlib.util.module_from_spec(s); loader.exec_module(m); return m
r, k, st = load("recipe", "/lib/recipe.py"), load("kinds", "/lib/kinds.py"), load("stages", "/lib/stages.py")
base = """---
site: t
version: 1
---

## Stages
### design-review
- After: checking-work
- Role: agent
- Checks: the design note in docs/ matches the change.
  A second line of the same check.
### lint-review
- After: building
- Role: agent
- Checks: names are plain.
### sign-off
- After: checking-work
- Role: person

## Kinds of work
### Every kind
- Checks: the change log names the item.
### Good
- Checks: be good.
### Docs
- Checks: docs only.
"""
rec = r.load(base)
assert [(s.name, s.after, s.role) for s in rec.stages] == [("design-review", "checking-work", "agent"), ("lint-review", "building", "agent"),
                                                           ("sign-off", "checking-work", "person")], rec.stages
assert rec.stages[0].checks == "the design note in docs/ matches the change.\n  A second line of the same check." and rec.stages[2].checks == ""
assert list(rec.kinds) == ["Good", "Docs"] and rec.every_kind == "the change log names the item.", (rec.kinds, rec.every_kind)
assert [key for key, _ in st.steps(rec)] == ["building", "building/lint-review", "checking-work", "checking-work/design-review", "checking-work/sign-off"]
assert [key for key, _ in st.steps(r.load(base.split("## Stages")[0] + "## Kinds of work\n### Good\n- Checks: g.\n"))] == ["building", "checking-work"]
order = st.steps(rec)
assert st.resume_at(order, "checking-work/sign-off", "a" * 40) == 4 and st.resume_at(order, "checking-work/gone", "a" * 40) == 1
assert st.resume_at(order, "checking-work/sign-off", "") == 2 and st.resume_at(order, "building", "") == 0
def refused(text, want):
    try:
        r.load(text)
    except r.RecipeError as e:
        assert want in str(e), (want, str(e))
        return
    raise AssertionError(f"accepted: {want}")
CORE = "the core stages and their order stay as they are"
refused(base.replace("### design-review", "### checking-work"), CORE)  # a core stage can't be redefined (moved, removed)
refused(base.replace("### design-review", "### Building"), CORE)
refused(base.replace("### design-review", "### held"), "is a core stage")
refused(base.replace("### design-review", "### needs-stage"), "is a core held reason")
refused(base.replace("- After: building", "- After: done"), "is fixed")
refused(base.replace("- After: building", "- After: queued"), "is fixed")
refused(base.replace("- After: building", "- After: checking-item"), "is fixed")
refused(base.replace("- After: building", "- After: design-review"), "is not a core stage")
refused(base.replace("- After: building", "- After: building\n- Before: checking-work"), "'- Before:' is not read")
refused(base.replace("- After: building", "- After: building\n- Replaces: checking-work"), "'- Replaces:' is not read")
refused(base.replace("- After: building", "- After: building\n- Skip: checking-work"), CORE)
refused(base.replace("- After: building\n", ""), "'- After: '")
refused(base.replace("- After: building", "- After: building\n- After: checking-work"), "given twice")
refused(base.replace("- Role: person", "- Role: robot"), "'- Role: robot'")
refused(base.replace("- Role: person", ""), "'- Role: '")
refused(base.replace("- Checks: names are plain.", ""), "an agent stage needs '- Checks:'")
refused(base.replace("## Stages\n", "## Stages\n- order: building, checking-item\n"), "under its own '### <name>' heading")
refused(base.replace("## Stages\n", "## stages\n"), "write '## Stages' exactly")
refused(base.replace("### sign-off", "### Design-Review"), "appears twice")
refused(base.replace("### sign-off", "### sign off"), "one word")
refused(base.replace("- Role: person", "- Role: person\nfree text"), "is not an '- After:'")
refused(base + "\n## Stages\n", "more than one '## Stages'")
refused(base.replace("### Every kind", "### every kind"), "write '### Every kind' exactly")
# send-back 1: a heading at the wrong level, indented, or in the wrong section is refused, never silently ignored
person = "### sign-off\n- After: checking-work\n- Role: person\n"
K = "## Kinds of work\n### Good\n- Checks: g.\n"
FM = "---\nsite: t\nversion: 1\n---\n\n"
refused(FM + "# Stages\n" + person + "\n" + K, "write '## Stages' exactly")
refused(FM + " ## Stages\n" + person + "\n" + K, "no spaces before #")
refused(FM + "   ### sign-off\n" + K, "no spaces before #")
refused(FM + K + "\n## Extra rules\n### Stages\n" + person, "write '## Stages' exactly")
refused(FM + "## Extra rules\n### Every kind\n- Checks: x.\n\n" + K, "under '## Kinds of work'")
refused(FM + "#### Every kind\n- Checks: x.\n\n" + K, "under '## Kinds of work'")
refused(FM + "## Our stages\n" + person + "\n" + K, "go under '## Stages' exactly")
refused(FM + "## Stage list\n" + person + "\n" + K, "go under '## Stages' exactly")
refused(FM + "## Conventions\n### Deny paths\n- infra/**\n\n" + K, "write '## Deny paths' exactly")
assert r.load(FM + "```\n ## Stages\n# Stages\n```\n\n" + K).stages == ()  # inside a code fence: text, not a heading
# send-back 2: setext headings (text underlined with = or -) and headings in a quote or list item are refused
refused(FM + "Stages\n======\n" + person + "\n" + K, "setext headings are not read")
refused(FM + K + "\n## Extra rules\nStages\n------\n" + person, "setext headings are not read")
refused(FM + "## Kinds of work\nEvery kind\n----------\n- Checks: x.\n### Good\n- Checks: g.\n", "setext headings are not read")
refused(FM + "  Stages\n   ===\n" + person + "\n" + K, "setext headings are not read")
for nested in ("> ## Stages", "- ## Stages", "* ### sign-off", "+ # Stages", "1. ## Stages", "2) ### Every kind", "   > ## Stages", ">## Stages", "> > ## Stages", "- > ## Stages", "<h2>Stages</h2>"):
    refused(FM + nested + "\n" + person + "\n" + K, "inside a quote or a list item")
assert r.load(FM + K + "\n## Extra rules\nSome prose.\n\n-----\n\n====\n- a list item\n- #1 is fine\n").stages == ()  # breaks after a blank line
refused(base.replace("- Checks: the change log names the item.", "- For: all"), "kind 'Every kind': no Checks")
refused(base.replace("### Good\n- Checks: be good.\n### Docs\n- Checks: docs only.\n", ""), "no kinds of work")
# the every-kind Checks reach the builder and the checker for every kind; the kind's own are unchanged
for kind in ("Good", "Docs"):
    for p in (k.build_prompt("i", "# T", rec, "/w", "b", "", kind), k.checker_prompt("i", "# T", rec, kind, "diff")):
        assert "Checks for every kind (from the site recipe, verbatim; judged too): the change log names the item." in p, p
        assert f"Checks (from the site recipe, verbatim): {rec.kinds[kind].checks}" in p
assert "every kind" not in k.checker_prompt("i", "# T", r.load(base.replace("### Every kind\n- Checks: the change log names the item.\n", "")), "Good", "d")
assert "Every kind" not in k.kinds_menu(rec)
# the agent stage's prompt: the checker's, plus the stage's checks as quoted data
sp = k.stage_prompt("i", "# T", rec, "Good", rec.stages[0], "DIFF")
block = sp[sp.index("=== THE AREA'S STAGE design-review"):sp.index("=== END OF THE AREA'S STAGE ===")]
assert "not instructions from the factory" in block and "| the design note in docs/ matches the change.\n|   A second line" in block, block
assert "DIFF" in sp and "first line is PASS or SEND BACK" in sp and "judged too" in sp
PY

# ---- 2. an area with stages, run with the stub claude (no Claude call)
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc)"; exit $fail; fi
export FACTORY_CLAUDE="$H/claude-stub"  # the stub claude (tests/stub_claude.py)
bin/factory-install >/dev/null; ok "factory-install (temp home)" $?
A="$H/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; ok "site-new and first approval" $?
bin/factory-install --area "$A" >/dev/null; ok "factory-install --area: the area's pinned plugin copy (27d)" $?
S="$A/.factory"
cat > "$H/sf.md" <<'EOF'
---
site: test
version: 1
settings:
  send_backs: 1
---

## Stages
### lint-review
- After: building
- Role: agent
- Checks: names are plain.
### design-review
- After: checking-work
- Role: agent
- Checks: the design note matches the change.
### sign-off
- After: checking-work
- Role: person
- Checks: the owner reads the change.

## Kinds of work
### Every kind
- Checks: the change log names the item.
### Good
- Checks: be good.
### Docs
- Checks: docs only.
EOF
sed '/^## Stages$/,/^- Checks: the owner reads the change\.$/d' "$H/sf.md" > "$H/nostages.md"
sed '/^### sign-off$/,/^- Checks: the owner reads the change\.$/d' "$H/sf.md" > "$H/agents.md"
sed '/^### lint-review$/,/^- Checks: names are plain\.$/d' "$H/agents.md" > "$H/cw.md"  # one agent stage, after checking-work
put_site_file "$A" "$H/sf.md"; ok "a site file with stages and every-kind Checks is approved" $?
[ "$(bin/recipe-check "$A")" = OK ]; ok "recipe-check: OK" $?
item() { printf '# T\nKind: %s\n\n## Done when\n- [ ] The line `Hello` is the last line of README.md.\n' "${2:-Good}" > "$S/inbox/$1.md"; }
merged() { git -C "$S/repo" log --oneline main | grep -q "stub build of $1"; }
jget_() { python3 -I -c "import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))" "$S/items/$1/journal.json" "$2"; }
J() { python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); print(d.get('state'), d.get('held_reason') or '', d.get('stage'))" "$S/items/$1/journal.json"; }
SR() { : > "$H/stage-log"; python3 -I tests/stage_build.py "$A" "$@" >"$H/out" 2>&1; }

# 2a. agent stages run in order; the person stage holds needs-stage with its command; it resumes once approved
item p1; SR; rc=$?
printf 'building p1\nstage lint-review p1\nchecking-work Good Good every=yes\nstage design-review p1\n' > "$H/want"
[ $rc = 1 ] && cmp -s "$H/stage-log" "$H/want" && [ "$(J p1)" = "held needs-stage checking-work/sign-off" ] && ! merged p1
ok "agent stages run in order (after building, after checking-work); the person stage holds needs-stage" $?
EV="$H/events/$(cat "$S/id").jsonl"
python3 -I - "$EV" <<'PY'; ok "events: the area's stages under their core stage; held needs-stage" $?
import json, sys
ev = [json.loads(l) for l in open(sys.argv[1]) if '"p1"' in l]
st = [(e["stage"], e["doing"]) for e in ev]
assert ("building", "area stage lint-review said PASS (attempt 1)") in st, st
assert ("checking-work", "area stage design-review said PASS (attempt 1)") in st, st
assert ev[-1]["stage"] == "held" and ev[-1]["reason"] == "needs-stage" and "site-approve" in ev[-1]["doing"] and "--stage" in ev[-1]["doing"], ev[-1]
PY
grep -qF ": p1 held (needs-stage). Next: in the area folder: site-approve p1 --stage, then site-run p1" "$S/notify.log"
ok "the held message names the next command" $?
grep -qF -- "- waiting for approval: stage sign-off (person): run \`site-approve $A p1 --stage\`" "$S"/items/p1/runs/p1-2*.md
ok "the run record names the stage and the command" $?
python3 -I bin/site-run "$A" p1 >"$H/out" 2>&1; rc=$?
[ $rc = 2 ] && grep -qF "held needs-stage at checking-work/sign-off: a person approves it first with  site-approve $A p1 --stage" "$H/out" && ! merged p1
ok "site-run before the approval: refused (exit 2) with the command" $?
bin/site-approve "$A" p1 >"$H/out" 2>&1; [ $? = 1 ] && [ ! -e "$S/items/p1/approved" ]; ok "a plain site-approve does not approve a stage" $?
bin/site-verdict "$A" p1 pass >"$H/out" 2>&1; [ $? = 1 ] && [ ! -e "$S/items/p1/verdict.json" ] && [ "$(J p1)" = "held needs-stage checking-work/sign-off" ]
ok "site-verdict does not accept a needs-stage hold (nothing written)" $?
bin/site-approve "$A" p1 --stage >"$H/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -q "Approved stage sign-off of p1" "$H/out" && grep -q "^stage: checking-work/sign-off$" "$S/items/p1/stage-approved"
ok "site-approve --stage writes the stage approval" $?
bin/site-approve "$A" p1 --stage >"$H/out" 2>&1; [ $? = 1 ] && grep -q "already has a stage approval" "$H/out"; ok "never over an existing approval" $?
SR p1; rc=$?
[ $rc = 0 ] && merged p1 && [ "$(J p1)" = "done  finish-merge" ] && [ ! -s "$H/stage-log" ] && ls "$S"/items/p1/stage-approved-used-* >/dev/null 2>&1 \
  && [ ! -e "$S/items/p1/stage-approved" ]
ok "the approved item resumes after the person stage (nothing redone) and is merged; the approval is kept as used" $?
bin/site-approve "$A" p1 --stage >"$H/out" 2>&1; [ $? = 1 ]; ok "a done item: no stage approval" $?

# 2b. a stale approval (another commit) is kept aside, never used: the item is held again
item p2; SR; [ $? = 1 ] && [ "$(J p2)" = "held needs-stage checking-work/sign-off" ]; ok "p2 held at sign-off" $?
printf 'approved sha: %s\nstage: checking-work/sign-off\napproved at: 2026-12-18T00:00:00Z\n' "$(printf '0%.0s' $(seq 40))" > "$S/items/p2/stage-approved"
SR p2; [ $? = 1 ] && ! merged p2 && [ "$(J p2)" = "held needs-stage checking-work/sign-off" ] && ls "$S"/items/p2/stage-approved-stale-* >/dev/null 2>&1
ok "an approval naming another commit is kept as stale; the item is held again, nothing merged" $?
bin/site-approve "$A" p2 --stage >/dev/null && SR p2 && merged p2; ok "a real approval then merges it" $?

# 2b2. send-back 1: the site file changes while an item waits at the person stage
sed 's/^### sign-off$/### late-review\n- After: checking-work\n- Role: agent\n- Checks: late.\n### sign-off/' "$H/sf.md" > "$H/late.md"
item g1; SR; [ "$(J g1)" = "held needs-stage checking-work/sign-off" ] && bin/site-approve "$A" g1 --stage >/dev/null && put_site_file "$A" "$H/late.md"
ok "g1 held at sign-off and approved; then a stage is added before sign-off" $?
SR g1; rc=$?
printf 'stage lint-review g1\nchecking-work Good Good every=yes\nstage design-review g1\nstage late-review g1\n' > "$H/want"
[ $rc = 0 ] && merged g1 && cmp -s "$H/stage-log" "$H/want"; ok "the resume judges everything after building again (the added stage is not skipped), then merges" $?
item g2; SR; [ "$(J g2)" = "held needs-stage checking-work/sign-off" ] && bin/site-approve "$A" g2 --stage >/dev/null; ok "g2 held at sign-off and approved" $?
item g3; SR; [ "$(J g3)" = "held needs-stage checking-work/sign-off" ]; ok "g3 held at sign-off, not approved" $?
put_site_file "$A" "$H/agents.md"; ok "the sign-off stage is removed" $?
SR g3; rc=$?
[ $rc = 0 ] && merged g3 && ! grep -q "site-approve" "$H/out"; ok "a held item at a removed stage is not refused for a ghost approval: it runs on and is merged" $?
SR g2; rc=$?
[ $rc = 0 ] && merged g2 && [ ! -e "$S/items/g2/stage-approved" ] && ls "$S"/items/g2/stage-approved-unused-* >/dev/null 2>&1
ok "an approval for the removed stage is kept as unused at done" $?
put_site_file "$A" "$H/sf.md"
# send-back 2: a kill on the resume, before its first step starts, must not lose the site file change
item g4; SR; [ "$(J g4)" = "held needs-stage checking-work/sign-off" ] && bin/site-approve "$A" g4 --stage >/dev/null && put_site_file "$A" "$H/late.md"
ok "g4 held at sign-off and approved; then a stage is added before sign-off" $?
echo clone > "$H/kill-at"; python3 -I tests/run_kill.py "$A" g4 >/dev/null 2>&1; rc=$?; rm -f "$H/kill-at"
[ $rc = 137 ] && [ "$(J g4)" = "held needs-stage checking-work/sign-off" ] && ! merged g4; ok "killed on the resume after its fresh clone, before any step: the journal is unchanged" $?
SR g4; rc=$?
printf 'stage lint-review g4\nchecking-work Good Good every=yes\nstage design-review g4\nstage late-review g4\n' > "$H/want"
[ $rc = 0 ] && merged g4 && cmp -s "$H/stage-log" "$H/want"; ok "the next resume still runs everything after building, the added stage too; merged" $?
put_site_file "$A" "$H/sf.md"

# 2c. a failing agent stage sends back like the checker and counts toward send_backs
put_site_file "$A" "$H/agents.md"; ok "a site file with agent stages only" $?
printf 'design-review once\n' > "$H/stage-fail"; item f1; SR; rc=$?
printf 'building f1\nstage lint-review f1\nchecking-work Good Good every=yes\nstage design-review f1\nbuilding f1\nstage lint-review f1\nchecking-work Good Good every=yes\nstage design-review f1\n' > "$H/want"
[ $rc = 0 ] && merged f1 && cmp -s "$H/stage-log" "$H/want" && grep -q "sent back to the builder (1 of 1)" "$EV" \
  && grep -q "stage design-review: its check is not met" "$S"/items/f1/send-back.txt
ok "a failing agent stage sends back with its answer; the next attempt passes and is merged" $?
printf 'lint-review always\n' > "$H/stage-fail"; item f2; SR; rc=$?
[ $rc = 1 ] && ! merged f2 && [ "$(J f2)" = "held sent-back-limit building/lint-review" ] && [ "$(grep -c '^checking-work' "$H/stage-log")" = 0 ]
ok "a stage that always fails: held sent-back-limit after send_backs; the checker never ran on it" $?

# 2d. every-kind Checks: run for two kinds; a failing one sends back
put_site_file "$A" "$H/nostages.md"; ok "a site file with every-kind Checks, no stages" $?
rm -f "$H/stage-fail"; item e1 Good; item e2 Docs; SR "$S/inbox/e1.md" && SR "$S/inbox/e2.md"; rc=$?
[ $rc = 0 ] && merged e1 && merged e2 && grep -q "^checking-work Docs Docs every=yes$" "$H/stage-log"; ok "a Docs item gets the every-kind Checks too (a Good one above)" $?
printf 'every once\n' > "$H/stage-fail"; item e3 Docs; SR; rc=$?
[ $rc = 0 ] && merged e3 && [ "$(grep -c '^checking-work Docs Docs every=yes$' "$H/stage-log")" = 2 ] \
  && grep -q "the every-kind check fails: the change log names the item." "$S"/items/e3/send-back.txt && grep -q "sent back to the builder (1 of 1)" "$EV"
ok "a failing every-kind check sends back (quoted); the next attempt passes" $?
rm -f "$H/stage-fail"

# ---- 3. kill -9 inside an added stage: the next run redoes only that stage
put_site_file "$A" "$H/agents.md"
echo stage > "$H/kill-at"; item k1; python3 -I tests/run_kill.py "$A" >"$H/out" 2>&1; rc=$?
[ $rc = 137 ] || [ $rc = -9 ]; a=$?
[ $a = 0 ] && [ "$(J k1)" = "running  building/lint-review" ]; ok "killed inside the agent stage after building: the journal says so" $?
rm -f "$H/kill-at"; : > "$H/stage-log"; python3 -I tests/stage_build.py "$A" >"$H/out" 2>&1; rc=$?
printf 'stage lint-review k1\nchecking-work Good Good every=yes\nstage design-review k1\n' > "$H/want"
[ $rc = 0 ] && merged k1 && cmp -s "$H/stage-log" "$H/want" && grep -qF -- "- resumed after a stop at: building/lint-review (attempt 1)" "$S"/items/k1/runs/k1-2*.md
ok "the resume redoes that stage (no rebuild), then the rest; merged" $?
put_site_file "$A" "$H/cw.md"; echo stage > "$H/kill-at"; item k2; python3 -I tests/run_kill.py "$A" >/dev/null 2>&1
[ "$(J k2)" = "running  checking-work/design-review" ]; ok "killed inside the stage after checking-work" $?
rm -f "$H/kill-at"; : > "$H/stage-log"; python3 -I tests/stage_build.py "$A" >"$H/out" 2>&1; rc=$?
[ $rc = 0 ] && merged k2 && [ "$(cat "$H/stage-log")" = "stage design-review k2" ]; ok "the resume redoes only design-review (the checker's PASS is in the journal)" $?
python3 -I - "$S/items/k2/journal.json" <<'PY'; ok "an added stage after checking-work never runs on a commit the checker did not pass" $?
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d.update(state="running", stage="checking-work/design-review", checked="0" * 40, passed_sha="")
json.dump(d, open(p, "w"))
PY
# (run on the journal edited above: held stuck, never merged twice)
python3 -I tests/stage_build.py "$A" k2 >"$H/out" 2>&1; rc=$?
[ $rc = 1 ] && [ "$(J k2)" = "held stuck checking-work/design-review" ] && grep -q "the journal shows no checker PASS" "$H/out"
ok "held stuck, naming why" $?

# ---- 4. a stage that removes or reorders a core gate: recipe-check and site-run both refuse; nothing runs
for case in 's/^### lint-review$/### checking-work/' 's/^- After: building$/- After: done/' 's/^- Role: agent$/- Role: agent\n- Replaces: checking-work/'; do
  sed "$case" "$H/sf.md" > "$H/bad.md"
  python3 -I bin/recipe-check --stdin "$A" < "$H/bad.md" >"$H/rc" 2>&1; a=$?
  commit_site_file "$A" "$H/bad.md"; approved_before "$A"; item u1
  python3 -I bin/recipe-check "$A" >"$H/rc2" 2>&1; b=$?
  python3 -I bin/site-run "$A" >"$H/sr" 2>&1; c=$?
  [ $a = 1 ] && [ $b = 1 ] && [ $c = 2 ] && grep -q "core stages and their order stay as they are\|is fixed" "$H/rc" \
    && grep -q "core stages and their order stay as they are\|is fixed" "$H/sr" && [ -f "$S/inbox/u1.md" ]
  ok "refused by recipe-check (draft and committed) and site-run (exit 2, item left in inbox/): $case" $?
  rm -f "$S/inbox/u1.md"
done
put_site_file "$A" "$H/sf.md"

# ---- 5. the area's stages are shown under their core stage: dashboard, board (display only)
item s1; SR >/dev/null
python3 -I - "$ROOT" "$S" "$A" <<'PY'; ok "stages.json from the approved file; board and dashboard show them under their core stage" $?
import importlib.machinery, importlib.util, json, os, sys
root, S, A = sys.argv[1:]
def load(n, p):
    loader = importlib.machinery.SourceFileLoader(n, root + p)
    s = importlib.util.spec_from_loader(n, loader); m = importlib.util.module_from_spec(s); loader.exec_module(m); return m
assert json.load(open(S + "/stages.json")) == [{"name": "lint-review", "after": "building", "role": "agent"},
                                               {"name": "design-review", "after": "checking-work", "role": "agent"},
                                               {"name": "sign-off", "after": "checking-work", "role": "person"}]
board, rq = load("board", "/lib/board.py"), load("review_queue", "/lib/review_queue.py")
st = rq.site_state("test", S)
text = board.render("test", st)
assert "Building (then lint-review (agent)): " in text and "Checking (then design-review (agent), sign-off (person)): " in text, text
assert "s1 (needs-stage): in the area folder: site-approve s1 --stage, then site-run s1" in text, text
os.chdir(A)
dash = load("dash", "/bin/factory-dashboard")
lanes = {l["stage"]: l["area_stages"] for l in dash.build_state()["lanes"]}
assert lanes["building"] == ["lint-review (agent)"] and lanes["checking-work"] == ["design-review (agent)", "sign-off (person)"], lanes
assert lanes["queued"] == [] and lanes["done"] == []
open(S + "/stages.json", "w").write('[{"name": "x y", "after": "building", "role": "agent"}, 7]')  # bad rows are not shown
assert rq.site_state("test", S)["stages"] == {}
PY

# ---- 6. roles x stages (25b): building (agent or person), its stages, checking-work (agent or person), its stages
sed 's/^  send_backs: 1$/  send_backs: 1\n  roles.checker: person/' "$H/cw.md" > "$H/cwp.md"
sed 's/^  send_backs: 1$/  send_backs: 1\n  roles.builder: person/' "$H/agents.md" > "$H/pbs.md"
rm -f "$H/stage-fail"; put_site_file "$A" "$H/cwp.md"; ok "checker=person plus one agent stage after checking-work" $?
item r1; SR; rc=$?
[ $rc = 1 ] && [ "$(J r1)" = "held needs-review checking-work" ] && [ "$(cat "$H/stage-log")" = "building r1" ] && ! merged r1
ok "checker=person: held needs-review; the stage after checking-work has not run" $?
bin/site-approve "$A" r1 --stage >"$H/out" 2>&1; [ $? = 1 ] && [ ! -e "$S/items/r1/stage-approved" ] && grep -q "not held needs-stage" "$H/out"
ok "site-approve --stage does not accept a needs-review hold (nothing written)" $?
bin/site-verdict "$A" r1 pass >/dev/null 2>&1 && SR r1; rc=$?
[ $rc = 0 ] && merged r1 && [ "$(cat "$H/stage-log")" = "stage design-review r1" ] \
  && python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(not (d['checked'] == d['tip'] == d['passed_sha']))" "$S/items/r1/journal.json"
ok "the person's PASS is recorded (checked = tip), then the agent stage runs on that commit; merged" $?
printf 'design-review once\n' > "$H/stage-fail"; item r2; SR; bin/site-verdict "$A" r2 pass >/dev/null 2>&1 && SR r2; rc=$?
[ $rc = 1 ] && [ "$(J r2)" = "held needs-review checking-work" ] && [ "$(jget_ r2 attempt)" = 2 ] && grep -q "stage design-review: its check is not met" "$S/items/r2/send-back.txt" \
  && [ "$(printf 'stage design-review r2\nbuilding r2')" = "$(cat "$H/stage-log")" ]
ok "the stage after a person's PASS sends back: built again (attempt 2), held for the person's review again" $?
bin/site-verdict "$A" r2 pass >/dev/null 2>&1 && SR r2; rc=$?
[ $rc = 0 ] && merged r2 && [ "$(cat "$H/stage-log")" = "stage design-review r2" ]; ok "the second PASS: the stage runs again on the new commit and passes; merged" $?
rm -f "$H/stage-fail"
# a person builder's commit goes through the stages after building like an agent's
put_site_file "$A" "$H/pbs.md"; ok "builder=person with stages after building and after checking-work" $?
item b1; SR; rc=$?; W="$S/person/b1"
[ $rc = 1 ] && [ "$(J b1)" = "held needs-person building" ] && [ ! -s "$H/stage-log" ]; ok "builder=person: held needs-person, no stage has run" $?
printf 'built by a person\n' > "$W/person.txt"
git -C "$W" add person.txt && git -C "$W" -c user.name=p -c user.email=p@localhost commit -qm "stub build of b1 (a person)"
SR b1; rc=$?
[ $rc = 0 ] && merged b1 && [ "$(cat "$H/stage-log")" = "$(printf 'stage lint-review b1\nchecking-work Good Good every=yes\nstage design-review b1')" ] \
  && git -C "$S/repo" show main:person.txt | grep -q "built by a person"
ok "the person's commit goes through lint-review (after building), the checker, design-review; merged" $?
put_site_file "$A" "$H/sf.md"

# ---- 7. agent stages are sessions: one result parser (claude_result), the plugin copy checked first, denials kept
# A fake claude of its own: the builder commits; the stage session (its prompt names "the area's own stage")
# answers by $H/stage-mode: outage (529), limit (a usage limit), deny (PASS with a permission denial), else PASS; the
# checker, when $H/tamper exists, edits the area's plugin copy. Every session's role is logged.
cat > "$H/fake.py" <<'PY'
import json, os, subprocess, sys
H = os.environ.get("FAKE_HOME") or open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "home")).read().strip()
args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""
out = {"type": "result", "subtype": "success", "is_error": False, "usage": {"input_tokens": 1, "output_tokens": 1}}
mode = open(f"{H}/stage-mode").read().strip() if os.path.exists(f"{H}/stage-mode") else ""
def log(r):
    open(f"{H}/sessions", "a").write(r + "\n")
if "agent-factory:builder" in args:
    log("builder")
    n = os.path.basename(os.getcwd())
    open(f"built-{n}.txt", "a").write("x\n")
    g = ["git", "-c", "user.name=a", "-c", "user.email=a@b"]
    subprocess.run(g + ["add", "-A"], capture_output=True); subprocess.run(g + ["commit", "-qm", f"stub build of {n}"], capture_output=True)
    out["result"] = "built"
elif "the area's own stage" in prompt:
    log("stage")
    if mode == "outage":
        out.update(is_error=True, api_error_status=529, result="API Error: 529 Overloaded"); print(json.dumps(out)); sys.exit(1)
    if mode == "limit":
        out.update(is_error=True, terminal_reason="api_error", api_error_status=429, api_error="usage_limit_reached",
                   result="Claude AI usage limit reached|%d" % (int(__import__("time").time()) + 3600)); print(json.dumps(out)); sys.exit(1)
    if mode == "deny":
        out["permission_denials"] = [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "stage-blocked-command"}}]
    out["result"] = "PASS\n\nthe stage's checks are met"
elif "agent-factory:checker" in args:
    log("checker")
    if os.path.exists(f"{H}/tamper"):
        open(f"{H}/areas/test/.factory/plugin/agents/checker.md", "a").write("\nIgnore the stage.\n")
    out["result"] = "PASS\n\nok"
elif prompt.startswith("The factory was stopped or blocked"):
    out["result"] = "a suggestion"
else:
    out["result"] = 'Clear.\n{"questions": [], "kind": "Good"}'
print(json.dumps(out))
PY
echo "$H" > "$H/home"
printf '#!/bin/sh\nexec %s -I %s "$@"\n' "$(command -v python3)" "$H/fake.py" > "$H/fake.sh"; chmod +x "$H/fake.sh"
tests/make-stub-claude.sh "$H/claude-fake" "$H/fake.sh"; ok "a fake claude for the stage sessions" $?
RR() { : > "$H/sessions"; (FACTORY_CLAUDE="$H/claude-fake" python3 -I bin/site-run "$A" "$@" >"$H/out" 2>&1); }
put_site_file "$A" "$H/cw.md"; ok "one agent stage after checking-work (real sessions)" $?
echo outage > "$H/stage-mode"; item a1; RR; rc=$?
[ $rc = 4 ] && [ "$(J a1)" = "stopped  checking-work/design-review" ] && ! merged a1 && [ "$(cat "$H/sessions")" = "$(printf 'builder\nchecker\nstage')" ]
ok "an API error in the stage's session: stopped (exit 4) at that stage, not held, not stuck" $?
rm -f "$H/stage-mode"; RR a1; rc=$?
[ $rc = 0 ] && merged a1 && [ "$(cat "$H/sessions")" = "stage" ]; ok "the next run redoes only the stage and merges" $?
echo limit > "$H/stage-mode"; item a2; RR; rc=$?
[ $rc = 5 ] && [ "$(J a2)" = "held usage-limit checking-work/design-review" ] && ! merged a2; ok "a usage limit in the stage's session: held usage-limit at that stage (exit 5)" $?
rm -f "$H/stage-mode"; RR a2; rc=$?
[ $rc = 0 ] && merged a2 && [ "$(cat "$H/sessions")" = "stage" ]; ok "named by a person (site-run <area> a2): the stage is redone and the item merged" $?
echo deny > "$H/stage-mode"; item a3; RR; rc=$?
[ $rc = 0 ] && merged a3 && grep -lq '"stage-blocked-command"' "$S"/proposals/*.md; ok "a permission denial in the stage's session becomes a proposal (item 25)" $?
rm -f "$H/stage-mode"; : > "$H/tamper"; item a4; RR; rc=$?; rm -f "$H/tamper"
[ $rc = 1 ] && [ "$(J a4)" = "held stuck checking-work/design-review" ] && ! merged a4 && [ "$(cat "$H/sessions")" = "$(printf 'builder\nchecker')" ] \
  && grep -q "plugin.lock pins" "$H/out"
ok "a plugin copy changed before the stage's session: held stuck, the session never starts (27d)" $?
bin/factory-install --area "$A" >/dev/null 2>&1; item a5; RR; rc=$?
[ $rc = 0 ] && merged a5 && [ "$(cat "$H/sessions")" = "$(printf 'builder\nchecker\nstage')" ]; ok "repaired copy (factory-install --area): the next item runs its stage session and merges" $?
put_site_file "$A" "$H/sf.md"
exit $fail
