#!/usr/bin/env bash
# Item 28: factory-login <area> (or no argument inside an area): `claude auth login` with the area's own CLAUDE_CONFIG_DIR and the
# real HOME, USER and LOGNAME; `claude auth status`; then the wall check. A stub claude stands in (no real login, no browser, no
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
. tests/site-file.sh
A="$H/areas/one"; mkdir -p "$A/sub"; printf '# one\n' > "$A/README.md"
bin/site-new "$A" >/dev/null; approve_new "$A"; ok "site-new <area>" $?
bin/factory-install >/dev/null && bin/factory-install --area "$A" >/dev/null; ok "factory-install (and --area)" $?
S="$A/.factory"
real_user="${USER:-$(id -un)}"

# ---- 1. the area as an argument: login, status, wall check, in that order, one line each
: > "$H/calls"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ]; ok "factory-login <area>: exit 0 (logged in, no row OPEN)" $?
[ "$(sed -n 1p "$H/calls" | cut -d' ' -f1-2)" = "auth login" ] && [ "$(sed -n 2p "$H/calls" | cut -d' ' -f1-2)" = "auth status" ] && [ "$(sed -n 3p "$H/calls")" = session ]; ok "calls in order: auth login, auth status, then the wall check's sessions" $?
grep -qF "cfg=$S/config " "$H/calls" && grep -qF "home=$HOME " "$H/calls" && grep -qF "user=$real_user " "$H/calls"; ok "the area's own CLAUDE_CONFIG_DIR and the real HOME and USER" $?
[ "$(grep -c "^factory-login:" "$H/out")" = 4 ] && grep -qF "logging in" "$H/out" && grep -qF "logged in" "$H/out" && grep -qF "wall check (about 40 s)" "$H/out"; ok "one short line per step, as it goes" $?
! grep -q "secret@example.invalid" "$H/out" "$H/err"; ok "the status text (an email) is never shown" $?

# ---- 2. no argument: inside the area, and inside a folder of it
: > "$H/calls"
( cd "$A" && "$ROOT/bin/factory-login" ) >"$H/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qF "cfg=$S/config " "$H/calls"; ok "no argument inside the area: the same area, exit 0" $?
: > "$H/calls"
( cd "$A/sub" && "$ROOT/bin/factory-login" ) >"$H/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qF "cfg=$S/config " "$H/calls"; ok "no argument inside a folder of the area: the area holding it" $?

# ---- 3. a failed login: exit 1, no status, no wall check
: > "$H/calls"; : > "$H/login-fail"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && [ "$(wc -l < "$H/calls" | tr -d ' ')" = 1 ] && grep -q "^auth login" "$H/calls"; ok "failed login: exit 1, nothing after it ran" $?
grep -qF "factory-login $A" "$H/err"; ok "...and it says how to try again" $?
rm -f "$H/login-fail"

# ---- 4. login finishes but the status says not logged in: exit 1, no wall check
: > "$H/calls"; : > "$H/status-out"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && grep -q "^auth status" "$H/calls" && ! grep -q '^session' "$H/calls"; ok "not logged in per status: exit 1, no wall check" $?
! grep -q "logged in $(basename "$A")" "$H/out"; ok "...and it never says 'logged in'" $?
rm -f "$H/status-out"

# ---- 5. a folder that is not an area: refused, exit 2, nothing run
P="$H/areas/plain"; mkdir -p "$P"; : > "$H/calls"
bin/factory-login "$P" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && [ ! -s "$H/calls" ] && [ ! -e "$P/.factory" ] && grep -qF "site-new" "$H/err"; ok "an argument that is not an area: exit 2, nothing run or made, names site-new" $?
( cd "$P" && "$ROOT/bin/factory-login" ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && [ ! -s "$H/calls" ]; ok "no argument outside any area: exit 2, nothing run" $?
bin/factory-login "$A" extra >/dev/null 2>&1; [ $? = 2 ] && [ ! -s "$H/calls" ]; ok "two arguments: exit 2" $?

# ---- 6. the wall check runs after a good login and its OPEN rows make the exit 1
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["sandbox"]["enabled"] = False
json.dump(d, open(p, "w"))
PY
: > "$H/calls"
bin/factory-login "$A" >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && grep -q '^session' "$H/calls" && grep -q "OPEN" "$H/out"; ok "a row OPEN after login: exit 1, the OPEN rows shown" $?

[ "$fail" = 0 ]
