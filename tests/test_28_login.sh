#!/usr/bin/env bash
# Item 28: factory-login <area> (or no argument inside an area): `claude auth login` with the area's own CLAUDE_CONFIG_DIR and the
# real HOME, USER and LOGNAME; then `claude auth status`. A stub claude stands in (no real login, no browser, no
# network); it logs every call to $AGENT_FACTORY_HOME/calls, and the files login-fail / status-out beside it switch its answers.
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
FB="$H/fakebin"; mkdir -p "$FB"
# the stub: the session env is an allowlist, so its modes are files beside it (AGENT_FACTORY_HOME is passed)
cat > "$FB/claude-fake" <<'FAKE'
#!/usr/bin/env bash
H="${AGENT_FACTORY_HOME:?}"
case "${1:-}" in
  auth)
    echo "$1 $2 cfg=${CLAUDE_CONFIG_DIR:-} home=${HOME:-} user=${USER:-} logname=${LOGNAME:-}" >> "$H/calls"
    [ "$2" = login ] && [ -e "$H/login-fail" ] && { echo "login failed" >&2; exit 1; }
    [ "$2" = status ] && [ -e "$H/status-out" ] && { echo '{"loggedIn": false}'; exit 1; }
    [ "$2" = login ] && { echo "Opening browser..."; exit 0; }
    echo '{"loggedIn": true, "email": "secret@example.invalid"}'; exit 0;;
  *) echo "session" >> "$H/calls"
     echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1;;
esac
FAKE
chmod +x "$FB/claude-fake"
if ! tests/make-stub-claude.sh "$FB/claude-bin" "$FB/claude-fake"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$FB/claude-bin"
unset CLAUDE_CONFIG_DIR
A="$H/areas/one"; S="$A/.factory"; mkdir -p "$A/sub" "$S/config" "$S/shell/tmp"  # as set_up_area of lib/v1/delivery/session.py makes it
echo 0123456789abcdef > "$S/id"; echo '{}' > "$S/config/settings.json"
real_user="${USER:-$(id -un)}"

# ---- 1. the area as an argument: login, then status, one line each
: > "$H/calls"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ]; ok "factory-login <area>: exit 0 (logged in)" $?
[ "$(cut -d' ' -f1-2 "$H/calls")" = "$(printf 'auth login\nauth status')" ]; ok "calls in order: auth login, auth status, and no session" $?
grep -qF "cfg=$S/config " "$H/calls" && grep -qF "home=$HOME " "$H/calls" && grep -qF "user=$real_user " "$H/calls"; ok "the area's own CLAUDE_CONFIG_DIR and the real HOME and USER" $?
[ "$(grep -c "^factory-login:" "$H/out")" = 2 ] && grep -qF "logging in" "$H/out" && grep -qF "logged in" "$H/out"; ok "one short line per step, as it goes" $?
! grep -q "secret@example.invalid" "$H/out" "$H/err"; ok "the status text (an email) is never shown" $?

# ---- 2. no argument: inside the area, and inside a folder of it
: > "$H/calls"
( cd "$A" && "$ROOT/bin/factory-login" ) >"$H/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qF "cfg=$S/config " "$H/calls"; ok "no argument inside the area: the same area, exit 0" $?
: > "$H/calls"
( cd "$A/sub" && "$ROOT/bin/factory-login" ) >"$H/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qF "cfg=$S/config " "$H/calls"; ok "no argument inside a folder of the area: the area holding it" $?

# ---- 3. a failed login: exit 1, no status
: > "$H/calls"; : > "$H/login-fail"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && [ "$(wc -l < "$H/calls" | tr -d ' ')" = 1 ] && grep -q "^auth login" "$H/calls"; ok "failed login: exit 1, nothing after it ran" $?
grep -qF "factory-login $A" "$H/err"; ok "...and it says how to try again" $?
rm -f "$H/login-fail"

# ---- 4. login finishes but the status says not logged in: exit 1
: > "$H/calls"; : > "$H/status-out"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && grep -q "^auth status" "$H/calls"; ok "not logged in per status: exit 1" $?
! grep -q "logged in $(basename "$A")" "$H/out"; ok "...and it never says 'logged in'" $?
rm -f "$H/status-out"

# ---- 5. a folder that is not an area: refused, exit 2, nothing run
P="$H/areas/plain"; mkdir -p "$P"; : > "$H/calls"
bin/factory-login "$P" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && [ ! -s "$H/calls" ] && [ ! -e "$P/.factory" ] && grep -qF "is not an area" "$H/err"; ok "an argument that is not an area: exit 2, nothing run or made, and it says so" $?
( cd "$P" && "$ROOT/bin/factory-login" ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && [ ! -s "$H/calls" ]; ok "no argument outside any area: exit 2, nothing run" $?
bin/factory-login "$A" extra >/dev/null 2>&1; [ $? = 2 ] && [ ! -s "$H/calls" ]; ok "two arguments: exit 2" $?

# ---- 6. an area whose settings are not made yet: exit 2, nothing run
mv "$S/config/settings.json" "$S/config/kept"; : > "$H/calls"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; [ $? = 2 ] && [ ! -s "$H/calls" ] && grep -qF "has no settings" "$H/err"; ok "no settings yet: exit 2, nothing run" $?

[ "$fail" = 0 ]
