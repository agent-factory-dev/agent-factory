#!/usr/bin/env bash
# Item 32: factory-setup, run from inside a repo: refuses outside a git repo and with no factory.md on main; makes and approves
# the area; a rerun skips what is done; the bot-alive check never mistakes another process; the step log is written.
# A stub claude stands in (as in test_28); --no-discord keeps the bot out; the bot check is called directly.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
H="$AGENT_FACTORY_HOME"
AR="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-areas.XXXXXX")" && pwd -P)"  # areas sit beside the factory home, never inside it
trap 'kill "${P1:-0}" "${P2:-0}" 2>/dev/null; rm -rf "${H:?}" "${AR:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
FB="$H/fakebin"; mkdir -p "$FB"
cat > "$FB/claude-fake" <<'FAKE'
#!/usr/bin/env bash
H="${AGENT_FACTORY_HOME:?}"
case "${1:-}" in
  auth) echo "$1 $2" >> "$H/calls"
        [ "$2" = login ] && { echo "Opening browser..."; exit 0; }
        echo '{"loggedIn": true}'; exit 0;;
  *) echo "session" >> "$H/calls"
     echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1;;
esac
FAKE
chmod +x "$FB/claude-fake"
if ! tests/make-stub-claude.sh "$FB/claude-bin" "$FB/claude-fake"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$FB/claude-bin" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@localhost GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@localhost
unset CLAUDE_CONFIG_DIR FACTORY_BOT_HOME
bin/factory-install >/dev/null
SETUP="$ROOT/bin/factory-setup"

# a repo with an origin; main holds README.md only
mkrepo() {  # <name>
  git init -q --bare -b main "$H/origin-$1.git" && git clone -q "$H/origin-$1.git" "$AR/$1" 2>/dev/null \
    && ( cd "$AR/$1" && git checkout -q -b main 2>/dev/null; printf '# %s\n' "$1" > README.md && git add README.md && git commit -q -m init && git push -q -u origin main )
}
addfm() {  # <name> [extra line at the end of factory.md]: factory.md from the template, pushed to main
  ( cd "$AR/$1" && sed "s/{{site}}/$1/" "$ROOT/templates/factory.md" > factory.md && { [ -z "${2:-}" ] || printf '\n%s\n' "$2" >> factory.md; } \
    && git add factory.md && git commit -q -m fm && git push -q origin main )
}
mkdir -p "$AR/plain"

# ---- 1. outside a git repo
( cd "$AR/plain" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && grep -q "not inside a git repo" "$H/err" && [ ! -e "$AR/plain/.factory" ]; ok "outside a git repo: exit 2, nothing made" $?

# ---- 2. no factory.md on main
mkrepo one; : > "$H/calls"
( cd "$AR/one" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && grep -q "no factory.md on main" "$H/err" && [ ! -e "$AR/one/.factory" ] && [ -z "$(git -C "$AR/one" status --porcelain)" ]; ok "no factory.md on main: exit 2, says so, nothing made, no PR or commit" $?

# ---- 3. made and approved (from a folder inside the repo)
addfm one; mkdir -p "$AR/one/sub"; A="$AR/one"; S="$A/.factory"
( cd "$A/sub" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] || { cat "$H/out" "$H/err"; }
[ $rc = 0 ] && [ -f "$S/id" ] && [ -f "$S/plugin.lock" ] && [ -f "$S/setup-login.ok" ]; ok "makes the area, pins the plugin, logs in (exit 0, run from a folder of the repo)" $?
sha="$(git -C "$A" show main:factory.md | shasum -a 256 | cut -c1-64)"
grep -q "$sha" "$S/site-file.approved" && grep -q "sha256 $sha" "$H/out"; ok "factory.md shown with its sha256 and approved by that sha" $?
grep -q "Setup done; items wait for a site file with prepare:" "$H/out"; ok "no prepare: line: ends with the wait message" $?
[ "$(grep -c '^auth login' "$H/calls")" = 1 ]; ok "factory-login ran once" $?

# ---- 4. the step log
grep -q "^20[0-9-]* [0-9:]* | step 1\." "$S/setup.log" && grep -q "step 3\." "$S/setup.log" && grep -q "factory.md sha256 $sha" "$S/setup.log"; ok "the timestamped step log is written" $?

# ---- 5. a rerun skips what is done
( cd "$A" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] && grep -q "already approved: kept" "$H/out" && grep -q "plugin copy is pinned: kept" "$H/out" && grep -q "already logged in" "$H/out" && [ "$(grep -c '^auth login' "$H/calls")" = 1 ]; ok "rerun: every done step skipped, no second login" $?
[ "$(grep -c 'factory-setup start' "$S/setup.log")" = 2 ]; ok "the log keeps both runs" $?

# ---- 6. without --yes a no stops (nothing approved)
mkrepo two; addfm two; B="$AR/two"
( cd "$B" && printf 'y\nn\n' | "$SETUP" --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && [ ! -e "$B/.factory/site-file.approved" ] && grep -q "not approved" "$H/err" && grep -q "setup.log" "$H/err"; ok "answering n to the approval: exit 1, not approved, the log named" $?

# ---- 7. a prepare: line (a plain line: this tree's recipe has no prepare key yet): the closing message points at site-add
mkrepo three; addfm three "prepare: true"; C="$AR/three"
( cd "$C" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] || cat "$H/out" "$H/err"
[ $rc = 0 ] && grep -q "Add items with site-add, run with site-run --all." "$H/out"; ok "with a prepare: line: the add and run message" $?

# ---- 8. the bot-alive check never mistakes another process
mkdir -p "$AR/other"
python3 - "$ROOT/bin/factory-setup" > "$H/alive.py" <<'PY'
import sys
print("import importlib.machinery, importlib.util, sys")
print(f"l = importlib.machinery.SourceFileLoader('fs', {sys.argv[1]!r}); s = importlib.util.spec_from_loader('fs', l)")
print("m = importlib.util.module_from_spec(s); l.exec_module(m)")
print("print(m.bot_alive(sys.argv[1]))")
PY
alive() { python3 -I "$H/alive.py" "$A"; }
[ "$(alive)" = False ]; ok "no pid file: not alive" $?
sleep 60 & P1=$!; echo $P1 > "$S/bot.pid"
[ "$(alive)" = False ]; ok "pid of an unrelated process (sleep): not alive" $?
( cd "$AR/other" && exec -a "python3 factory-bot run" sleep 60 ) & P2=$!
sleep 0.3; echo $P2 > "$S/bot.pid"
[ "$(alive)" = False ]; ok "a factory-bot run process in another folder: not alive" $?
kill $P2 2>/dev/null; wait $P2 2>/dev/null; ( cd "$A" && exec -a "python3 factory-bot run" sleep 60 ) & P2=$!
sleep 0.3; echo $P2 > "$S/bot.pid"
[ "$(alive)" = True ]; ok "a factory-bot run process in this repo: alive" $?
echo 999999 > "$S/bot.pid"; [ "$(alive)" = False ]; ok "a dead pid: not alive" $?
echo "junk" > "$S/bot.pid"; [ "$(alive)" = False ]; ok "a pid file with junk: not alive" $?

# ---- 9. the bot step stops, saying how, when no bot is set up above the repo
( cd "$A" && "$SETUP" --yes ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && grep -q "factory-bot setup" "$H/err"; ok "no bot.json above the repo: stops and names factory-bot setup" $?

[ "$fail" = 0 ]
