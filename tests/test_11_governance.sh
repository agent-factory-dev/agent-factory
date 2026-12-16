#!/usr/bin/env bash
# Item 11: ref guard, approval levels, site-approve, budget, keeps_working, site-check-wall on bad settings.
# Stub mode only (the stub builder can be told to also commit on main); temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
export FACTORY_STUB=1
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
unset FACTORY_STUB_CHECKER FACTORY_HOST_LOGIN
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
bin/site-new test >/dev/null; ok "site-new test" $?
bin/factory-install >/dev/null; ok "factory-install" $?
S="$AGENT_FACTORY_HOME/sites/test"; EV="$AGENT_FACTORY_HOME/events/test.jsonl"; R="$S/runs"; REPO="$S/repo"
mkdir -p "$(dirname "$EV")"
cp "$S/recipe.md" "$AGENT_FACTORY_HOME/recipe.good"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; [ -z "${2:-}" ] || printf '\n%s\n' "$2" >> "$S/inbox/$1.md"; }
fresh() { cp "$AGENT_FACTORY_HOME/recipe.good" "$S/recipe.md"; : > "$EV"; }
edit() { python3 -I - "$S/recipe.md" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1:]
t = open(p).read(); assert old in t, old
open(p, "w").write(t.replace(old, new, 1))
PY
}
# last event of an item: its stage and reason
held_reason() { python3 -I -c "
import json,sys
ev=[json.loads(l) for l in open('$EV') if json.loads(l)['item']=='$1']
print(ev[-1]['stage'], ev[-1].get('reason',''))"; }
stages() { python3 -I -c "
import json
print(' '.join(json.loads(l)['stage'] for l in open('$EV') if json.loads(l)['item']=='$1'))"; }
rec() { ls "$R/$1"-2*.md | tail -1; }

# ---- 1. ref guard: the builder also commits on main -> held stuck, record lists the ref
fresh; item refs "stub-builder: commit-main"
bin/site-run test "$S/inbox/refs.md" >"$AGENT_FACTORY_HOME/o1" 2>&1; [ $? = 1 ]; ok "ref change: exit 1" $?
[ "$(held_reason refs)" = "held stuck" ]; ok "ref change: held event reason stuck" $?
grep -q "^- held reason: stuck" "$(rec refs)" && grep -q "^- changed refs: refs/heads/main" "$(rec refs)"; ok "ref change: record has reason stuck and lists refs/heads/main" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-refs"; ok "ref change: nothing merged" $?
[ "$(git -C "$REPO" rev-parse --abbrev-ref HEAD)" = main ]; ok "ref change: repo left on main" $?
! grep -q '"stage": "checking-work"' <(grep '"item": "refs"' "$EV"); ok "ref change: checker never ran" $?

# ---- 2. amber (core default): merge done, told in the record and the summary
fresh; item amber
bin/site-run test "$S/inbox/amber.md" >"$AGENT_FACTORY_HOME/o2" 2>&1; [ $? = 0 ]; ok "amber merge: exit 0" $?
grep -q "^Told Eoin: merged item-amber" "$AGENT_FACTORY_HOME/o2"; ok "amber: summary tells Eoin" $?
sed -n '/^## Told Eoin/,/^## Outcome/p' "$(rec amber)" | grep -q "merged item-amber into main"; ok "amber: record 'Told Eoin' section" $?
[ "$(held_reason amber)" = "done " ]; ok "amber: done" $?

# ---- 3. red merge: held needs-approval -> site-approve -> site-run goes straight to finish
fresh; edit "  merge: amber" "  merge: red"; item gated
bin/site-run test "$S/inbox/gated.md" >"$AGENT_FACTORY_HOME/o3" 2>&1; [ $? = 1 ]; ok "red merge: exit 1 (held)" $?
[ "$(held_reason gated)" = "held needs-approval" ]; ok "red merge: held event reason needs-approval" $?
grep -q "^- held reason: needs-approval" "$(rec gated)" && grep -q "merge (red)" "$(rec gated)" && grep -q "site-approve test gated" "$(rec gated)"; ok "red merge: record names the action, reason and clear command" $?
grep -q "site-approve test gated" "$AGENT_FACTORY_HOME/o3"; ok "red merge: output prints the clear command" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-gated"; ok "red merge: not merged yet" $?
bin/site-run test gated >/dev/null 2>&1; [ $? = 2 ]; ok "site-run <item> without approval: refused (exit 2)" $?
bin/site-approve test nosuch >/dev/null 2>&1; [ $? = 1 ]; ok "site-approve refuses an item that is not held" $?
n=$(grep -c . "$EV")
bin/site-approve test gated >/dev/null; [ $? = 0 ] && [ -f "$R/gated.approved" ]; ok "site-approve writes runs/gated.approved" $?
bin/site-run test gated >"$AGENT_FACTORY_HOME/o3b" 2>&1; rc=$?; [ $rc = 0 ] || cat "$AGENT_FACTORY_HOME/o3b"; [ $rc = 0 ]; ok "approved: site-run <item> finishes (exit 0)" $?
git -C "$REPO" log --oneline main | grep -q "Merge item-gated"; ok "approved: merged into main" $?
[ "$(held_reason gated)" = "done " ] && [ "$(grep -c '"stage": "building"' "$EV")" = 2 ]; ok "approved: done, no second build" $?
[ ! -f "$R/gated.approved" ]; ok "approved: marker consumed" $?
grep -q "^- resumed: yes" "$(rec gated)" && grep -q "^- recipe sha256: [0-9a-f]\{64\}" "$(rec gated)"; ok "approved: record says resumed, has recipe sha256" $?
# an approval does not cover a branch that changed afterwards
fresh; edit "  merge: amber" "  merge: red"; item tamper
bin/site-run test "$S/inbox/tamper.md" >/dev/null 2>&1
bin/site-approve test tamper >/dev/null
( cd "$REPO" && git checkout -q item-tamper && echo x > sneaky.txt && git add sneaky.txt && git -c user.name=a -c user.email=a@b commit -q -m sneaky && git checkout -q main )
bin/site-run test tamper >/dev/null 2>&1; [ $? = 2 ]; ok "branch changed after approval: refused (exit 2)" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-tamper"; ok "branch changed after approval: not merged" $?

# ---- 4. budget: items_per_day 1 -> the second item is held over-budget, no building
rm -f "$R"/*.md; fresh; edit "items_per_day: 5" "items_per_day: 1"; item first; sleep 1; item second
bin/site-run test "$S/inbox/first.md" >/dev/null 2>&1; [ $? = 0 ]; ok "budget 1: first item done" $?
bin/site-run test "$S/inbox/second.md" >"$AGENT_FACTORY_HOME/o4" 2>&1; [ $? = 1 ]; ok "budget 1: second item exit 1" $?
[ "$(held_reason second)" = "held over-budget" ] && [ "$(stages second)" = "queued held" ]; ok "budget 1: held over-budget, no check or build" $?
grep -q "^- held reason: over-budget" "$(rec second)"; ok "budget 1: record has the reason" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-second"; ok "budget 1: not merged" $?

# ---- 5. keeps_working: failing -> send-back naming the command; passing -> done
fresh; edit "  - git status --short" "  - test -f never-there.txt"; item kwfail "stub-checker: pass"
bin/site-run test "$S/inbox/kwfail.md" >/dev/null 2>&1; [ $? = 1 ]; ok "failing keeps_working: not done (exit 1)" $?
python3 -I - "$EV" <<'PY'
import json, sys
ev = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["item"] == "kwfail"]
sb = [e for e in ev if e["stage"] == "sent-back"]
assert sb and all("keeps_working failed" in e["reason"] and "never-there.txt" in e["reason"] for e in sb), sb
assert ev[-1]["stage"] == "held" and ev[-1]["reason"] == "sent-back-limit", ev[-1]
PY
ok "failing keeps_working: send-back names the command; held sent-back-limit" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-kwfail"; ok "failing keeps_working: not merged" $?
fresh; edit "  - git status --short" "  - test -f stub-kwpass.txt"; item kwpass
bin/site-run test "$S/inbox/kwpass.md" >/dev/null 2>&1; [ $? = 0 ]; ok "passing keeps_working: done" $?
! grep -q "sent-back" "$EV"; ok "passing keeps_working: no send-back" $?

# ---- 6. keeps_working runs with a clean env: a token the caller has set prints nothing
fresh; edit "  - git status --short" '  - printf "tok=[%s] home=%s\n" "$GITHUB_TOKEN" "$HOME"; false'; item kwenv "stub-checker: pass"
GITHUB_TOKEN=sekret-token-123 bin/site-run test "$S/inbox/kwenv.md" >"$AGENT_FACTORY_HOME/o6" 2>&1
grep -q "tok=\[\] home=$S/shell" "$EV"; ok "keeps_working env: token empty, HOME is the site shell" $?
! grep -rq "sekret-token-123" "$EV" "$R" "$AGENT_FACTORY_HOME/o6"; ok "keeps_working env: the token appears nowhere" $?

# ---- 7. site-check-wall on an unreadable settings.json: no traceback, an OPEN row naming the file
fresh; cp "$S/config/settings.json" "$AGENT_FACTORY_HOME/settings.good"
printf '{bad' > "$S/config/settings.json"
out="$(bin/site-check-wall --static test 2>&1)"; rc=$?
[ $rc = 1 ] && ! printf '%s' "$out" | grep -q Traceback && printf '%s' "$out" | grep -q "OPEN.*$S/config/settings.json"; ok "bad settings.json: OPEN row naming the file, no traceback, exit 1" $?
item badwall; bin/site-run test "$S/inbox/badwall.md" >/dev/null 2>&1; [ $? = 2 ] && [ -f "$S/inbox/badwall.md" ]; ok "bad settings.json: site-run refuses, item stays in inbox/" $?
printf '\xff[]' > "$S/config/settings.json"
out="$(bin/site-check-wall --static test 2>&1)"; [ $? = 1 ] && ! printf '%s' "$out" | grep -q Traceback; ok "non-UTF-8 settings.json: no traceback" $?
cp "$AGENT_FACTORY_HOME/settings.good" "$S/config/settings.json"
exit $fail
