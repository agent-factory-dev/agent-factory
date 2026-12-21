#!/usr/bin/env bash
# Item 06: site-run with the stub claude (tests/stub_claude.py; no Claude calls): one item to done, one to held after send-backs.
# Uses a temp AGENT_FACTORY_HOME, never the repo's .factory-home.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
# the wall's "binary pinned" row needs a real executable: a compiled stub, never the owner's claude
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
A="$AGENT_FACTORY_HOME/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; ok "site-new <area>" $?
approve_new "$A"; ok "approve the site file" $?
bin/factory-install >/dev/null && bin/factory-install --area "$A" >/dev/null; ok "factory-install (and --area)" $?
S="$A/.factory"; EV="$AGENT_FACTORY_HOME/events/$(cat "$A/.factory/id").jsonl"; R() { echo "$S/items/$1/runs"; }
mkdir -p "$(dirname "$EV")"
stages() { python3 -c "
import json,sys
print(' '.join(json.loads(l)['stage'] for l in open('$EV') if json.loads(l)['item']=='$1'))"; }

# ---- 0. inside another sandbox (a Claude session's Bash: no ps, no events), site-run refuses before touching anything
printf '# Probe\n## Done when\n- [ ] x\n' > "$S/inbox/sbx.md"
for deny in '(deny process-exec (literal "/bin/ps"))' "(deny file-write* (subpath \"$AGENT_FACTORY_HOME/events\"))"; do
  sandbox-exec -p "(version 1)(allow default)$deny" bin/site-run "$A" sbx >"$AGENT_FACTORY_HOME/o0" 2>&1; c=$?
  [ "$c" = 2 ] && grep -q "plain terminal, not inside a sandbox" "$AGENT_FACTORY_HOME/o0" && [ -f "$S/inbox/sbx.md" ] && [ ! -e "$S/items/sbx" ] \
    && { [ ! -f "$EV" ] || ! grep -q '"sbx"' "$EV"; }; ok "inside a sandbox ($(echo "$deny" | cut -c7-22)): site-run refuses (exit 2), the item stays in inbox/, no event" $?
done
rm "$S/inbox/sbx.md"

# ---- 1. one item to done (checker fails once, then passes: one send-back)
sed 's/^# .*/# Add a version flag/' tests/fixtures/item-clear.md > "$S/inbox/aaa-good.md"
cp tests/fixtures/item-clear.md "$S/inbox/zzz-second.md"; touch -t 202001010000 "$S/inbox/aaa-good.md"  # aaa is the older file (no sleep)
with_checker fail-once bin/site-run "$A" >"$AGENT_FACTORY_HOME/o1" 2>&1; ok "oldest inbox item runs; exit 0" $?
[ -f "$S/items/aaa-good/item.md" ] && [ ! -f "$S/inbox/aaa-good.md" ] && [ -f "$S/inbox/zzz-second.md" ]; ok "the oldest item moved to its home items/aaa-good/, the other stayed" $?
git -C "$S/repo" log --oneline main | grep -q "Merge item-aaa-good"; ok "branch item-aaa-good merged into main" $?
git -C "$S/repo" cat-file -e main:stub-aaa-good.txt; ok "built file is on main" $?
[ "$(stages aaa-good)" = "queued checking-item checking-item building building checking-work checking-work sent-back building building checking-work checking-work done" ]; ok "events in docs/events.md order" $?
python3 -c "
import json
ev=[json.loads(l) for l in open('$EV')]
assert all(e['stage']!='building' or 'minutes' not in e or 'tokens' in e for e in ev)
assert any(e['stage']=='building' and e.get('tokens')==100 for e in ev)
assert any(e['stage']=='sent-back' and e.get('reason') for e in ev)"; ok "stage ends carry minutes/tokens; sent-back has a reason" $?
for want in "recipe version: 1" "building (attempt 1)" "building (attempt 2)" "checking-work (attempt 1)" "checking-work (attempt 2)" "checking-item" "finish (local-merge)" "attempt 1: SEND BACK" "attempt 2: PASS" "outcome: done" "| total |"; do
  grep -qF -- "$want" "$(R aaa-good)"/aaa-good-2*.md; ok "record has '$want'" $?
done
echo "--- run output:"; cat "$AGENT_FACTORY_HOME/o1"

# ---- 2. one item to held after send_backs send-backs (default 2: three builds)
: > "$EV"
mkdir -p "$S/inbox"; sed 's/^# .*/# Stuck one/' tests/fixtures/item-clear.md > "$S/inbox/stuck.md"
with_checker fail bin/site-run "$A" "$S/inbox/stuck.md" >"$AGENT_FACTORY_HOME/o2" 2>&1; [ $? = 1 ]; ok "always-failing checker: exit 1 (held)" $?
[ "$(stages stuck)" = "queued checking-item checking-item building building checking-work checking-work sent-back building building checking-work checking-work sent-back building building checking-work checking-work held" ]; ok "events: two send-backs, then held" $?
grep '"item": "stuck"' "$EV" | tail -1 | grep -q '"stage": "held".*"reason": "..*"'; ok "held event has a reason" $?
! git -C "$S/repo" log --oneline main | grep -q "item-stuck"; ok "held item is not merged into main" $?
[ "$(git -C "$S/repo" symbolic-ref HEAD)" = refs/heads/main ] && [ "$(git -C "$S/repo" rev-parse --is-bare-repository)" = true ]; ok "repo is bare and HEAD is main" $?
grep -q "outcome: held" "$(R stuck)"/stuck-2*.md; ok "record says held" $?
[ "$(grep -c 'SEND BACK' "$(R stuck)"/stuck-2*.md)" -ge 3 ]; ok "record lists every checker verdict" $?
cat "$AGENT_FACTORY_HOME/o2"

# ---- 3. a vague item is held by the item check, nothing built
: > "$EV"; cp tests/fixtures/item-vague.md "$S/inbox/vague.md"
bin/site-run "$A" "$S/inbox/vague.md" >"$AGENT_FACTORY_HOME/o3" 2>&1; rc=$?; cat "$AGENT_FACTORY_HOME/o3"; [ $rc = 1 ]; ok "vague item: exit 1" $?
[ "$(stages item-vague)$(stages vague)" = "queued checking-item held" ]; ok "vague item: no building" $?

# ---- 4. bug fix: "Not logged in" inside a good answer is not a login failure (fake claude on PATH)
mkdir -p "$AGENT_FACTORY_HOME/fakebin"
cat > "$AGENT_FACTORY_HOME/fakebin/claude" <<'FAKE'
#!/usr/bin/env bash
if [ "$(cat "$(dirname "$0")/mode" 2>/dev/null)" = nologin ]; then
  echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1
fi
echo '{"type":"result","subtype":"success","is_error":false,"result":"Restated. Note: the item says Not logged in and /login are shown.\n{\"questions\": [], \"kind\": \"Task\"}","usage":{"input_tokens":1}}'
FAKE
chmod +x "$AGENT_FACTORY_HOME/fakebin/claude"
: > "$EV"
echo ok > "$AGENT_FACTORY_HOME/fakebin/mode"
(FACTORY_CLAUDE="$AGENT_FACTORY_HOME/fakebin/claude" bin/item-check "$A" tests/fixtures/item-clear.md >/dev/null 2>&1); ok "good answer mentioning 'Not logged in' passes item-check" $?
echo nologin > "$AGENT_FACTORY_HOME/fakebin/mode"
(FACTORY_CLAUDE="$AGENT_FACTORY_HOME/fakebin/claude" bin/item-check "$A" tests/fixtures/item-clear.md >/dev/null 2>&1); [ $? = 3 ]; ok "no_credential failure exits 3" $?
exit $fail
