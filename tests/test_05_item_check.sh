#!/usr/bin/env bash
# Item 05: item-check passes a clear item and holds a vague one, and both send events.
# Stub mode always; real agent when FACTORY_HOST_LOGIN=1 or the site is logged in.
# Uses a temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
bin/site-new test >/dev/null; ok "site-new test" $?
bin/factory-install >/dev/null; ok "factory-install" $?
EV="$AGENT_FACTORY_HOME/events/test.jsonl"; mkdir -p "$(dirname "$EV")"
R="$AGENT_FACTORY_HOME/sites/test/runs"

run_pair() { # $1 = label
  local label="$1"
  : > "$EV"; rm -f "${R:?}"/*.md
  bin/item-check test tests/fixtures/item-clear.md >"$AGENT_FACTORY_HOME/out1" 2>&1; ok "$label: clear item exits 0 (passes)" $?
  grep -q '"item": "item-clear".*"stage": "checking-item"' "$EV"; ok "$label: clear item sent checking-item" $?
  ! grep -q '"item": "item-clear".*"stage": "held"' "$EV"; ok "$label: clear item not held" $?
  bin/item-check test tests/fixtures/item-vague.md >"$AGENT_FACTORY_HOME/out2" 2>&1; [ $? = 1 ]; ok "$label: vague item exits 1 (held)" $?
  grep '"item": "item-vague"' "$EV" | grep -q '"stage": "held".*"reason": "..*"'; ok "$label: vague item sent held with a reason" $?
  ls "$R"/item-vague-*.md >/dev/null 2>&1 && grep -q '^- ' "$R"/item-vague-*.md; ok "$label: run record holds the reasons" $?
  ls "$R"/item-clear-*.md >/dev/null 2>&1; ok "$label: clear item has a run record" $?
  python3 -c "import json; [json.loads(l) for l in open('$EV')]"; ok "$label: events are valid JSON lines" $?
  echo "--- $label output (clear, then vague):"; cat "$AGENT_FACTORY_HOME/out1" "$AGENT_FACTORY_HOME/out2"
}

FACTORY_STUB=1 run_pair "stub"

# site not logged in: a distinct exit code, and the item is not held
# (a fake claude that says not-logged-in; never the owner's claude)
mkdir -p "$AGENT_FACTORY_HOME/fakebin"
cat > "$AGENT_FACTORY_HOME/fakebin/claude" <<'FAKE'
#!/usr/bin/env bash
[ "${1:-}" = "--version" ] && { echo "2.1.341 (Claude Code)"; exit 0; }
echo '{"type":"result","is_error":true,"api_error":"no_credential","result":"Not logged in - Please run /login"}'; exit 1
FAKE
chmod +x "$AGENT_FACTORY_HOME/fakebin/claude"
: > "$EV"
env -u FACTORY_HOST_LOGIN -u FACTORY_STUB FACTORY_CLAUDE="$AGENT_FACTORY_HOME/fakebin/claude" bin/item-check test tests/fixtures/item-vague.md >"$AGENT_FACTORY_HOME/o3" 2>&1; rc=$?
if [ "$rc" = 3 ]; then
  ok "site not logged in: exit 3" 0
  grep -q "/login" "$AGENT_FACTORY_HOME/o3"; ok "login command printed" $?
  ! grep -q '"stage": "held"' "$EV"; ok "not-logged-in item was not held" $?
elif [ "$rc" = 0 ] || [ "$rc" = 1 ]; then
  echo "skip not-logged-in check (the site is logged in)"
else
  ok "site not logged in: exit 3 (got $rc)" 1; cat "$AGENT_FACTORY_HOME/o3"
fi

if [ "${FACTORY_HOST_LOGIN:-}" = 1 ] || [ "$rc" = 0 ] || [ "$rc" = 1 ]; then
  unset FACTORY_STUB; run_pair "real"
else
  echo "SKIP: real run (needs a logged-in real Claude Code; the tests never use the owner's). After login: CLAUDE_CONFIG_DIR=<site>/config claude (then /login); or test-only: FACTORY_HOST_LOGIN=1 tests/test_05_item_check.sh"
fi
exit $fail
