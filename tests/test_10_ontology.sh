#!/usr/bin/env bash
# Item 10: core ontology, recipe-check, site-run preflight, factory-install from the commit.
# Stub claude only (tests/stub_claude.py); temp AGENT_FACTORY_HOME; no Claude session.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
# the wall's "binary pinned" row needs a real executable: a compiled stub, never the owner's claude
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
A="$AGENT_FACTORY_HOME/areas/test"; mkdir -p "$A"; printf "# test\n" > "$A/README.md"; S="$A/.factory"

. tests/site-file.sh
bin/site-new "$A" >/dev/null; ok "site-new <area>" $?
approve_new "$A"; ok "approve the site file" $?
EV="$AGENT_FACTORY_HOME/events/$(cat "$A/.factory/id").jsonl"  # events are keyed by the area id
bin/factory-install >/dev/null && pin_area "$A"; ok "factory-install (and --area)" $?
# the site file (recipe + settings) is factory.md on the trusted main: good copy kept; edits are made on sf.cur, committed and approved
GOOD="$AGENT_FACTORY_HOME/factory.good"; CUR="$AGENT_FACTORY_HOME/sf.cur"; cp "$A/factory.md" "$GOOD"; cp "$GOOD" "$CUR"
restore() { cp "$GOOD" "$CUR"; put_site_file "$A" "$GOOD"; }

# ---- 1. the template recipe passes
out="$(bin/recipe-check "$A")"; [ $? = 0 ] && [ "$out" = OK ]; ok "template recipe passes (OK, exit 0)" $?

# ---- 2. each refusal has its own failing recipe and a line naming the problem
# refuse NAME EXPECTED-TEXT  (the committed factory.md is already edited; restored after)
refuse() {
  out="$(bin/recipe-check "$A" 2>&1)"; rc=$?
  [ $rc = 1 ] && printf '%s\n' "$out" | grep -qF -- "$2"; ok "refuses: $1" $?
  [ "$(printf '%s\n' "$out" | wc -l)" -ge 1 ] || ok "problem lines for $1" 1
  restore
}
edit() { python3 -I - "$CUR" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1:]
t = open(p).read(); assert old in t, old
open(p, "w").write(t.replace(old, new, 1))
PY
  put_site_file "$A" "$CUR"
}
edit "  item: item" "  ticket: story";                 refuse "a word not in the core" "'ticket' is not a core term"
edit "  merge: amber" "  merge: green";                refuse "an approval below the core level" "merge is green, below the core level amber"
edit "  merge: amber" "  deploy: red";                 refuse "an approval for an unknown action" "'deploy' is not a core action"
edit "  merge: amber" "  merge: purple";               refuse "an approval with an unknown level" "not a level"
edit "site: test" "site:";                              refuse "a missing site" "missing site"
edit "version: 1" "other: 1";                           refuse "a missing version" "missing version"
edit "- Checks: every" "- Notes: every";                refuse "a kind with no Checks" "kind 'Task': no Checks"
edit '- Checks: every "Done when" line of the item is met and shown by a command or a file.' "- Checks:"; refuse "a kind with empty Checks" "kind 'Task': no Checks"
edit "  send_backs: 2" "  send_backs: 2
  models.checker: haiku";                               refuse "a haiku checker" "models.checker is 'haiku'"
edit "  send_backs: 2" "  send_backs: 2
  models.checker: claude-haiku-4-5";                    refuse "a full-name haiku checker" "may not be haiku"
edit "  send_backs: 2" "  send_backs: 9";             refuse "send_backs above the floor" "send_backs is '9'"
edit "  send_backs: 2" "  send_backs: 0";             refuse "send_backs below the floor" "send_backs is '0'"
edit "  finish: local-merge" "  finish: no-such-step"; refuse "a finish step not under finish/" "finish is 'no-such-step'"
edit "  item: item" "  item: item
  item: again";                                          refuse "a duplicate key" "duplicate key"
edit "version: 1" "version: 1
send_backs: 3";                                          refuse "a settings key in the recipe" "unknown front-matter key 'send_backs'"
edit "version: 1" "version: 1
models: x";                                              refuse "a models key in the recipe" "unknown front-matter key 'models'"
edit "words:
  item: item" "words: {item: x}";                        refuse "flow-style words (no traceback)" "block style"
printf -- '---\n\tbad: [\n---\n' > "$CUR"; put_site_file "$A" "$CUR"; refuse "unparsable front matter" "recipe-check:"
printf '\xff\xfe not utf8' > "$CUR"; commit_site_file "$A" "$CUR"; refuse "a recipe that is not text" "not UTF-8 text"
! bin/recipe-check "$A" 2>&1 | grep -q Traceback;        ok "recipe-check never prints a traceback" $?
edit "  send_backs: 2" "  send_backs: 4
  models.checker: opus"; out="$(bin/recipe-check "$A")"; [ "$out" = OK ]; ok "stricter settings (opus, 4) pass" $?
restore
edit "approvals:
  merge: amber" "approvals:
  merge: red
  export: red";                                          out="$(bin/recipe-check "$A")"; [ "$out" = OK ]; ok "raising a level passes" $?
restore
edit "keeps_working:" "budget:
  items_per_day: 0
keeps_working:";                                         out="$(bin/recipe-check "$A" 2>&1)"; [ "$out" = "budget: is no longer used (no item caps); it is ignored
OK" ]; ok "an old budget: block passes: ignored, one note, no refusal" $?
restore

# ---- 3. site-run on a bad recipe stops before any stage; the item stays in inbox/
cp tests/fixtures/item-clear.md "$S/inbox/one.md"
edit "version: 1" "version: 1
models: x"
grep -qx "sha256: $(site_sha "$A")" "$S/site-file.approved"; [ $? = 1 ]; ok "bad recipe: site-approve never approves it" $?
approved_before "$A"  # as an older plugin may have approved it: site-run must still refuse
bin/site-run "$A" >"$AGENT_FACTORY_HOME/o3" 2>&1; rc=$?
[ $rc = 2 ]; ok "bad recipe: site-run exits 2" $?
[ -f "$S/inbox/one.md" ] && [ -z "$(ls "$S/items" 2>/dev/null)" ]; ok "bad recipe: item still in inbox/ (no item home)" $?
[ ! -s "$EV" ] && [ -z "$(ls "$S/items" 2>/dev/null)" ]; ok "bad recipe: no event, no record" $?
grep -q "unknown front-matter key 'models'" "$AGENT_FACTORY_HOME/o3"; ok "bad recipe: the problem is printed" $?
restore

# ---- 4. docs/events.md and bin/ agree with core/ontology.yaml
python3 -I - "$ROOT" <<'PY'
import re, sys, importlib.util
root = sys.argv[1]
spec = importlib.util.spec_from_file_location("o", root + "/core/ontology.py")
o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
onto = o.load()
doc = open(root + "/docs/events.md").read()
table = re.search(r"^## Stages\n(.*?)(?=^## )", doc, re.M | re.S).group(1)
rows = re.findall(r"^\| `([a-z-]+)` \|", table, re.M)
assert sorted(rows) == sorted(onto["stages"]), (rows, onto["stages"])
assert rows[:len(onto["lanes"])] == onto["lanes"] and sorted(rows[len(onto["lanes"]):]) == sorted(onto["side"]), rows
assert len(rows) == len(set(rows))
reasons = re.search(r"^## Held reasons\n(.*?)(?=^## |\Z)", doc, re.M | re.S).group(1)
for r in onto["held_reasons"]:
    assert f"`{r}`" in reasons, r
PY
ok "docs/events.md stages and held reasons match core/ontology.yaml" $?
python3 -I - "$ROOT" <<'PY'
import re, sys, pathlib, importlib.util
root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("o", root / "core" / "ontology.py")
o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
bad = []
for f in sorted((root / "bin").iterdir()) + [root / "lib" / "wall.py"]:
    if not f.is_file() or f.suffix == ".pyc":
        continue
    # a stage list = three or more stage names inside quotes within one bracket/brace pair or line
    for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
        if len({s for s in o.load()["stages"] if re.search(r"""["']%s["']""" % s, line)}) >= 3:
            bad.append(f"{f.name}:{n}: {line.strip()}")
for b in bad: print(b)
sys.exit(1 if bad else 0)
PY
ok "no hard-coded stage list in bin/ or lib/" $?
! grep -rnE --exclude-dir=__pycache__ "(sent-back-limit|needs-approval|over-budget).*(sent-back-limit|needs-approval|over-budget)" bin/ lib/; ok "no held-reason list in bin/ or lib/" $?

# ---- 5. held events carry an ontology reason; the record carries the recipe sha256 and the reason
bin/factory-event test x held "stopped" reason=whatever >/dev/null 2>&1; [ $? = 2 ]; ok "factory-event refuses a held event with a reason outside the ontology" $?
bin/factory-event test x held "stopped" >/dev/null 2>&1; [ $? = 2 ]; ok "factory-event refuses a held event with no reason" $?
mkdir -p "$(dirname "$EV")"; : > "$EV"
rm -f "$S/inbox/"*.md; sed 's/^# .*/# Stuck one/' tests/fixtures/item-clear.md > "$S/inbox/stuck.md"
with_checker fail bin/site-run "$A" >/dev/null 2>&1; [ $? = 1 ]; ok "send-back limit: exit 1" $?
grep '"stage": "held"' "$EV" | tail -1 | grep -q '"reason": "sent-back-limit"'; ok "send-back limit -> reason sent-back-limit" $?
grep -q "^- held reason: sent-back-limit" "$S"/items/stuck/runs/stuck-2*.md; ok "record has held reason sent-back-limit" $?
want="$(site_sha "$A")"
grep -q "^- recipe sha256: $want" "$S"/items/stuck/runs/stuck-2*.md; ok "record carries the recipe's sha256" $?
: > "$EV"; cp tests/fixtures/item-vague.md "$S/inbox/vague.md"
bin/site-run "$A" >/dev/null 2>&1; [ $? = 1 ]; ok "vague item: exit 1" $?
grep '"stage": "held"' "$EV" | tail -1 | grep -q '"reason": "unclear"'; ok "item check -> reason unclear" $?
grep -q "^- held reason: unclear" "$S"/items/vague/runs/vague-check-*.md; ok "item-check record has held reason unclear" $?
bin/site-approve "$A" vague >"$AGENT_FACTORY_HOME/o_ap" 2>&1; rc=$?; [ $rc = 1 ] && [ "$(wc -l < "$AGENT_FACTORY_HOME/o_ap" | tr -d ' ')" = 1 ] && grep -q "vague is not held for approval (held unclear" "$AGENT_FACTORY_HOME/o_ap" && ! grep -q "Traceback\|rev-parse\|exit status" "$AGENT_FACTORY_HOME/o_ap"; ok "site-approve on an unclear item: one plain line, exit 1, no traceback" $?
# a merge that cannot happen holds the item as stuck
: > "$EV"; sed 's/^# .*/# Merge clash/' tests/fixtures/item-clear.md > "$S/inbox/clash.md"
printf '\nstub-builder: dirty\n' >> "$S/inbox/clash.md"  # commits a README change on its branch; the stub also moves the trusted main's README meanwhile: the merge conflicts
bin/site-run "$A" >/dev/null 2>&1; [ $? = 1 ]; ok "git failure at finish: exit 1" $?
grep '"stage": "held"' "$EV" | tail -1 | grep -q '"reason": "stuck"'; ok "git failure at finish -> reason stuck" $?
restore  # the stub's "main moved" commit (bin/site-run) is built from README.md alone, so factory.md must be put back

# ---- 6. the site's words are display only: in the builder prompt, never in events or records
python3 -I - "$ROOT" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("sr", sys.argv[1] + "/bin/site-run")
spec = importlib.util.spec_from_loader("sr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
r = "---\nsite: t\nversion: 1\nwords:\n  item: story\n  run: attempt\n---\n"
K = "\n## Kinds of work\n### K\n- Checks: x\n"
assert m.kinds.recipe_words(m.recipe_lib.load(r + K)) == {"item": "story", "run": "attempt"}
assert m.kinds.recipe_words(m.recipe_lib.load("---\nsite: t\nversion: 1\n---\n" + K)) == {}
PY
ok "recipe words are read for the builder prompt" $?
! grep -q "story" "$EV"; ok "events use core words" $?

# ---- 7. an OPEN static wall row: site-run refuses before any stage; item untouched
rm -f "$S/inbox/"*.md; : > "$EV"; cp tests/fixtures/item-clear.md "$S/inbox/two.md"
cp "$S/config/settings.json" "$AGENT_FACTORY_HOME/settings.good"
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["sandbox"]["enabled"] = False
json.dump(d, open(p, "w"))
PY
bin/site-run "$A" >"$AGENT_FACTORY_HOME/o7" 2>&1; rc=$?
[ $rc = 2 ]; ok "OPEN wall row: site-run exits 2" $?
[ -f "$S/inbox/two.md" ] && [ ! -s "$EV" ]; ok "OPEN wall row: item in inbox/, no event" $?
grep -q "OPEN" "$AGENT_FACTORY_HOME/o7"; ok "OPEN wall row: the row is printed" $?
# the wall check itself crashing (settings.json is not JSON) must refuse too, never go
echo '{bad' > "$S/config/settings.json"
bin/site-run "$A" >"$AGENT_FACTORY_HOME/o7b" 2>&1; rc=$?
[ $rc = 2 ]; ok "wall check crash: site-run exits 2" $?
[ -f "$S/inbox/two.md" ] && [ ! -s "$EV" ]; ok "wall check crash: item in inbox/, no event" $?
cp "$AGENT_FACTORY_HOME/settings.good" "$S/config/settings.json"
bin/site-run "$A" >/dev/null 2>&1; ok "wall restored: site-run goes" $?

# ---- 7b. every python subprocess the factory starts uses -I; no test bypass in bin/ or lib/
! grep -rn "FACTORY_TEST_FAKE_CLAUDE" bin lib; ok "no FACTORY_TEST_FAKE_CLAUDE in bin/ or lib/" $?
! grep -rn "sys.executable" bin lib | grep -v '"-I"'; ok "every sys.executable subprocess passes -I" $?
# any path to a factory script (BIN / "x", ROOT / "bin" / "x") in a command must follow "-I" (a shebang would start it without -I)
! grep -rnE '(BIN|"bin") / "' bin lib | grep -v SourceFileLoader | grep -v '"-I"'; ok "every subprocess of a factory python script passes -I" $?

# ---- 8. factory-install installs the commit, never the working tree
T="$AGENT_FACTORY_HOME/repo-copy"; mkdir -p "$T"
cp -R .claude-plugin agents skills bin core lib finish bot templates config "$T"/
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
git -C "$T" init -q -b main && git -C "$T" add -A && git -C "$T" commit -qm base; ok "temp repo for the installer" $?
H2="$AGENT_FACTORY_HOME/home2"
AGENT_FACTORY_HOME="$H2" "$T/bin/factory-install" >/dev/null; ok "clean tree installs" $?
echo "# changed" >> "$(ls "$T"/skills/*/SKILL.md | head -1)"
AGENT_FACTORY_HOME="$H2" "$T/bin/factory-install" >"$AGENT_FACTORY_HOME/o8" 2>&1; [ $? = 1 ]; ok "edited tracked file under skills/: refused" $?
grep -q "uncommitted" "$AGENT_FACTORY_HOME/o8"; ok "the refusal says why" $?
echo "SECRET" > "$T/skills/untracked.txt"; ln -s /etc/hosts "$T/skills/link"
AGENT_FACTORY_HOME="$H2" "$T/bin/factory-install" >/dev/null 2>&1; [ $? = 1 ]; ok "untracked file under skills/: refused" $?
AGENT_FACTORY_HOME="$H2" "$T/bin/factory-install" --dirty >/dev/null 2>&1; ok "--dirty installs" $?
CUR="$H2/plugin/current"
[ ! -e "$CUR/skills/untracked.txt" ] && [ ! -e "$CUR/skills/link" ]; ok "installed copy has no untracked file" $?
! grep -q "# changed" "$CUR"/skills/*/SKILL.md; ok "installed copy has the committed text, not the edit" $?
[ -z "$(find "$CUR/" -type l)" ]; ok "installed copy has no symlink" $?
case "$(readlink "$CUR")" in *-dirty) ok "dirty install is named -dirty" 0;; *) ok "dirty install is named -dirty" 1;; esac
rm "$T/skills/untracked.txt" "$T/skills/link"; git -C "$T" checkout -q -- skills
ln -s /etc/hosts "$T/skills/link"; git -C "$T" add -A; git -C "$T" commit -qm link
AGENT_FACTORY_HOME="$H2" "$T/bin/factory-install" >/dev/null 2>&1; [ $? = 1 ]; ok "a committed symlink is refused" $?
exit $fail

