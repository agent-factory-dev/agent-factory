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
export FACTORY_SETUP_TEST=1
bin/factory-install >/dev/null
SETUP="$ROOT/bin/factory-setup"

# a repo with an origin; main holds README.md only
mkrepo() {  # <name>
  git init -q --bare -b main "$H/origin-${1//\//-}.git" && git clone -q "$H/origin-${1//\//-}.git" "$AR/$1" 2>/dev/null \
    && ( cd "$AR/$1" && git checkout -q -b main 2>/dev/null; printf '# %s\n' "$1" > README.md && git add README.md && git commit -q -m init && git push -q -u origin main )
}
addfm() {  # <name> [extra line at the end of factory.md; "FM:<line>" goes in the front matter]: factory.md from the template, pushed to main
  ( cd "$AR/$1" && sed "s/{{site}}/${1##*/}/" "$ROOT/templates/factory.md" > factory.md \
    && { case "${2:-}" in "") ;; FM:*) sed -i.bak "s/^version: 1/version: 1\n${2#FM:}/" factory.md; rm -f factory.md.bak;; *) printf '\n%s\n' "$2" >> factory.md;; esac; } \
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
mkdir -p "$S/ideas/trails" && printf "I1 keep me\n" > "$S/ideas/queue.md" && printf "t\n" > "$S/ideas/trails/I1.md"  # the owner's hand-run idea queue
( cd "$A" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] && grep -q "already approved: kept" "$H/out" && grep -q "plugin copy is pinned: kept" "$H/out" && grep -q "already logged in" "$H/out" && [ "$(grep -c '^auth login' "$H/calls")" = 1 ]; ok "rerun: every done step skipped, no second login" $?
[ "$(grep -c 'factory-setup start' "$S/setup.log")" = 2 ]; ok "the log keeps both runs" $?


# ---- 5b. factory.md changed after approval: the change is shown and approved, not a dead stop
( cd "$A" && printf '\n- Rule: keep it small\n' >> factory.md && git commit -qam change && git push -q origin main )
newsha="$(git -C "$A" show main:factory.md | shasum -a 256 | cut -c1-64)"
( cd "$A" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] || cat "$H/out" "$H/err"
[ $rc = 0 ] && grep -q "changed since approved" "$H/out" && grep -q "keep it small" "$H/out" && grep -q "$newsha" "$S/site-file.approved"; ok "factory.md changed after approval: change shown, approved by its new sha" $?
[ "$(cat "$S/ideas/queue.md")" = "I1 keep me" ] && [ "$(cat "$S/ideas/trails/I1.md")" = t ]; ok ".factory/ideas/ is left alone by a rerun and a re-approval" $?

# ---- 6. without --yes a no stops (nothing approved); --yes alone is refused outside tests
mkrepo two; addfm two; B="$AR/two"
( cd "$B" && printf 'y\nn\n' | "$SETUP" --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && [ ! -e "$B/.factory/site-file.approved" ] && grep -q "not approved" "$H/err" && grep -q "setup.log" "$H/err"; ok "answering n to the approval: exit 1, not approved, the log named" $?
( cd "$B" && env -u FACTORY_SETUP_TEST "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 2 ] && grep -q "for tests only" "$H/err" && [ ! -e "$B/.factory/site-file.approved" ]; ok "--yes without FACTORY_SETUP_TEST=1: refused, exit 2" $?

# ---- 7. prepare: read with the recipe parser
mkrepo three; addfm three "FM:prepare: uv sync --frozen"; C="$AR/three"
( cd "$C" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] || cat "$H/out" "$H/err"
[ $rc = 0 ] && grep -q "Add items with site-add, run with site-run --all." "$H/out" && grep -q "uv sync --frozen" "$H/out"; ok "front-matter prepare: the add and run message; the prepare line shown at approval" $?
mkrepo body; addfm body "prepare: uv sync --frozen"
( cd "$AR/body" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] && grep -q "items wait for a site file with prepare:" "$H/out"; ok "a prepare: line in the body is no prepare: the wait message" $?

# ---- 7a. preflight: with prepare:, a Python for main's .python-version must be findable the way prepare finds it
UVR="${FACTORY_TEST_UV:-$(ls /opt/homebrew/bin/uv /usr/local/bin/uv "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" 2>/dev/null | head -1)}"
if [ -z "$UVR" ]; then echo "note: no real uv installed: the Python preflight checks are not run"; else
mkrepo pyneed; addfm pyneed "FM:prepare: uv sync --frozen"
( cd "$AR/pyneed" && echo 3.99 > .python-version && git add .python-version && git commit -qm pin && git push -q origin main )
( cd "$AR/pyneed" && PATH="$(dirname "$UVR"):$PATH" "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] || cat "$H/out" "$H/err"
[ $rc = 1 ] && grep -q "the repo needs Python 3.99 and none was found" "$H/err" && grep -q 'run `uv python install 3.99`' "$H/err" \
  && ! grep -q "Setup done" "$H/out" "$H/err"; ok "prepare: and a .python-version no Python matches: stops with one line (the version, uv python install 3.99), no Setup done" $?
mkrepo pyok; addfm pyok "FM:prepare: uv sync --frozen"; HAVE="$(python3 -I -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
( cd "$AR/pyok" && echo "$HAVE" > .python-version && git add .python-version && git commit -qm pin && git push -q origin main )
( cd "$AR/pyok" && PATH="$(dirname "$UVR"):$PATH" "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] || cat "$H/out" "$H/err"
[ $rc = 0 ] && grep -q "Setup done. Add items" "$H/out"; ok "prepare: and a .python-version uv can find ($HAVE): Setup done" $?
fi
mkrepo pynone; addfm pynone; ( cd "$AR/pynone" && echo 3.99 > .python-version && git add .python-version && git commit -qm pin && git push -q origin main )
( cd "$AR/pynone" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] && grep -q "Setup done; items wait" "$H/out"; ok "no prepare:: the .python-version is not checked" $?

# ---- 7b. what is shown is escaped; a file with an escape character is refused, never printed raw
mkrepo esc; addfm esc; ( cd "$AR/esc" && printf '\n- Rule: hide\033[2J this\n' >> factory.md && git commit -qam esc && git push -q origin main )
( cd "$AR/esc" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && ! grep -q "$(printf '\033')" "$H/out" "$H/err" && grep -q "U+001B" "$H/out" "$H/err" && [ ! -e "$AR/esc/.factory/site-file.approved" ]; ok "an ESC in factory.md: refused, not approved, no raw escape code printed" $?
mkrepo tab; addfm tab; ( cd "$AR/tab" && printf '\n- Rule: a\tb\n' >> factory.md && git commit -qam tab && git push -q origin main )
( cd "$AR/tab" && "$SETUP" --yes --no-discord ) >"$H/out" 2>"$H/err"
grep -q 'a\\tb' "$H/out" && grep -q "^prepare: none" "$H/out"; ok "the file is shown through sitefile.shown (a tab as \\t), with the prepare line" $?

# ---- 8. the bot lock: one bot per bot home, held by the bot itself; nothing else is mistaken for it
cat > "$H/holder.py" <<'PY'
import importlib.util, sys, time
from pathlib import Path
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
fh = n.bot_lock(n.bot_home(Path.cwd()))
if fh is None:
    sys.exit("second bot refused")
time.sleep(120)
PY
printf '#!/usr/bin/env bash\nexec python3 -I "%s/holder.py" "%s"\n' "$H" "$ROOT" > "$H/fake-factory-bot"; chmod +x "$H/fake-factory-bot"
py() { python3 -I - "$ROOT" "$@"; }
mkdir -p "$AR/b1/.factory-bot" "$AR/b2"; : > "$AR/b1/.factory-bot/bot.json"
running() { py "$1" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
print(n.bot_running(sys.argv[2]))
PY
}
[ "$(running "$AR/b1/.factory-bot")" = False ]; ok "no bot.lock: not running" $?
sleep 60 & P1=$!; echo $P1 > "$AR/b1/.factory-bot/bot.pid"
[ "$(running "$AR/b1/.factory-bot")" = False ]; ok "a bot.pid naming an unrelated live process: not running (the lock decides)" $?
( cd "$AR/b1" && exec "$H/fake-factory-bot" ) >"$H/b1.out" 2>&1 & P2=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [ "$(running "$AR/b1/.factory-bot")" = True ] && break; sleep 0.5; done
[ "$(running "$AR/b1/.factory-bot")" = True ] && [ "$(cat "$AR/b1/.factory-bot/bot.pid")" = "$P2" ]; ok "a real exec hand-off (bash exec python): its lock is held, bot.pid names it" $?
( cd "$AR/b1" && "$H/fake-factory-bot" ) >"$H/b1b.out" 2>&1; [ $? != 0 ] && grep -q "second bot refused" "$H/b1b.out"; ok "a second bot on the same bot home is refused" $?
kill $P2 2>/dev/null; wait $P2 2>/dev/null; sleep 0.3
[ "$(running "$AR/b1/.factory-bot")" = False ]; ok "the bot ends: lock released, not running" $?
py "$AR/b1" <<'PY'; ok "bot_home: none at or below the area's top; a site folder that is itself a git repo keeps its own" $?
import importlib.util, os, subprocess, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
b = Path(sys.argv[2])
area = b / "inrepo"; os.makedirs(area / ".factory-bot"); os.makedirs(area / ".factory"); (area / ".factory" / "id").write_text("x\n")
os.makedirs(area / "sub")
assert n.bot_home(area) == b / ".factory-bot", n.bot_home(area)
assert n.bot_home(area / "sub") == b / ".factory-bot"
site = b / "siterepo"; subprocess.run(["git", "init", "-q", str(site)], check=True); os.makedirs(site / ".factory-bot")
os.makedirs(site / "a" / ".factory"); (site / "a" / ".factory" / "id").write_text("x\n"); os.makedirs(site / "a" / ".factory-bot")
assert n.bot_home(site) == site / ".factory-bot", n.bot_home(site)
assert n.bot_home(site / "a") == site / ".factory-bot", n.bot_home(site / "a")
PY

# ---- 9. no real .factory-bot/ above the repo: stops and says what to make
mkrepo nobot; addfm nobot; mkdir -p "$AR/nobot/.factory-bot"; : > "$AR/nobot/.factory-bot/bot.json"
( cd "$AR/nobot" && "$SETUP" --yes ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 1 ] && grep -q "mkdir $AR/.factory-bot" "$H/err" && grep -q "factory-bot setup" "$H/err" && grep -q "setup.log" "$H/err"; ok "no real .factory-bot/ above the repo (one inside it does not count): stops, names mkdir and factory-bot setup" $?

# ---- 10. the installed plugin: bin/, lib/ and bot/ in the install; the owner's commands run from there; links in ~/.local/bin
FH="$H/fakehome"; mkdir -p "$FH/.local/bin"
inst() { ( unset AGENT_FACTORY_HOME; HOME="$FH" PATH="$FH/.local/bin:$PATH" "$ROOT/bin/factory-install" "$@" ); }
git -C "$ROOT" status --porcelain -- .claude-plugin agents skills core | grep -q . && FI=--dirty || FI=
inst $FI >"$H/inst.out" 2>&1; rc=$?
IP="$FH/.agent-factory/plugin/current"
[ $rc = 0 ] && [ -x "$IP/bin/factory-setup" ] && [ -f "$IP/lib/area.py" ] && [ -f "$IP/bot/cli.py" ] && [ -f "$IP/templates/factory.md" ] && [ -f "$IP/config/defaults.yaml" ]; ok "factory-install puts bin/, lib/, bot/, templates/, config/ and finish/ in the install" $?
[ "$(readlink "$FH/.local/bin/factory-setup")" = "$IP/bin/factory-setup" ] && [ -L "$FH/.local/bin/factory-login" ] && [ -L "$FH/.local/bin/site-approve" ] && [ -L "$FH/.local/bin/factory-bot" ] && [ -L "$FH/.local/bin/site-add" ] && [ -L "$FH/.local/bin/site-run" ] && [ -L "$FH/.local/bin/factory-dashboard" ] && [ ! -e "$FH/.local/bin/site-status" ]; ok "owner commands linked in ~/.local/bin to .../plugin/current/bin (only those that exist)" $?
rm "$FH/.local/bin/site-approve"; echo mine > "$FH/.local/bin/site-approve"
inst $FI >"$H/inst2.out" 2>&1; [ "$(cat "$FH/.local/bin/site-approve")" = mine ] && grep -q "warning:.*site-approve" "$H/inst2.out"; ok "a file there that is not our link is left alone, with a warning" $?
rm -rf "$FH/.local"; inst $FI >"$H/inst3.out" 2>&1; [ ! -e "$FH/.local" ] && grep -q "$FH/.agent-factory/plugin/current/bin/factory-setup" "$H/inst3.out"; ok "no ~/.local/bin: never made, the full path printed" $?
mkdir -p "$FH/.local/bin"; ( unset AGENT_FACTORY_HOME; HOME="$FH" PATH="/usr/bin:/bin" "$ROOT/bin/factory-install" $FI ) >"$H/inst4.out" 2>&1; [ ! -e "$FH/.local/bin/factory-setup" ]; ok "~/.local/bin not on PATH: no links" $?
inst $FI >/dev/null 2>&1
( cd "$H" && "$FH/.local/bin/factory-setup" --help ) | grep -q "usage: cd <repo>"; ok "the linked command runs from the install" $?
! grep -rl --exclude-dir=__pycache__ "$ROOT" "$IP/bin" "$IP/lib" "$IP/bot" 2>/dev/null | tee "$H/named" | grep -q .; ok "nothing in the install names the checkout" $?; cat "$H/named"

# ---- 11. the bot step end to end, run from the INSTALLED command with a stub bot: started once, one per bot home, test ask answered
mkrepo wb/four; addfm wb/four; mkdir -p "$AR/wb/.factory-bot"; : > "$AR/wb/.factory-bot/bot.json"; D="$AR/wb/four"
( for _ in $(seq 120); do
    [ -d "$D/.factory" ] && [ ! -e "$D/.factory/discord.json" ] && echo '{}' > "$D/.factory/discord.json"
    for f in "$AR"/wb/.factory-bot/asks/setup-test-*.json; do [ -e "$f" ] || continue; case "$f" in *.answer.json) continue;; esac
      printf '{"id":"%s","choice":"Yes"}' "$(basename "$f" .json)" > "${f%.json}.answer.json"; done
    sleep 0.5; done ) & P3=$!
( cd "$D" && FACTORY_BOT_CMD="$H/fake-factory-bot" "$IP/bin/factory-setup" --yes ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] || cat "$H/out" "$H/err"
kill $P3 2>/dev/null
BP="$(cat "$AR/wb/.factory-bot/bot.pid" 2>/dev/null)"
[ $rc = 0 ] && [ "$(running "$AR/wb/.factory-bot")" = True ] && grep -q "\"area\": \"$D\"" "$AR"/wb/.factory-bot/asks/setup-test-*.json && [ -f "$D/.factory/setup-test.ok" ]; ok "bot started from inside the site, test ask posted for this repo, Yes remembered" $?
( cd "$D" && FACTORY_BOT_CMD="$H/fake-factory-bot" "$IP/bin/factory-setup" --yes ) >"$H/out" 2>"$H/err"; rc=$?
[ $rc = 0 ] && grep -q "is running" "$H/out" && [ "$(cat "$AR/wb/.factory-bot/bot.pid")" = "$BP" ] && grep -q "already answered Yes" "$H/out"; ok "rerun: the live bot is accepted (same pid), no second bot, no second test ask" $?
kill "$BP" 2>/dev/null; sleep 0.3

# ---- 12. a bot without the lock (started before the lock existed) is never doubled
mkrepo wb/five; addfm wb/five; E="$AR/wb/five"
python3 -c 'import time; time.sleep(60)' & P4=$!
echo $P4 > "$AR/wb/.factory-bot/bot.pid"; rm -f "$AR/wb/.factory-bot/bot.lock"
( for _ in $(seq 60); do [ -d "$E/.factory" ] && [ ! -e "$E/.factory/discord.json" ] && echo '{}' > "$E/.factory/discord.json"; sleep 0.5; done ) & P5=$!
( cd "$E" && FACTORY_BOT_CMD="$H/fake-factory-bot" "$IP/bin/factory-setup" --yes ) >"$H/out" 2>"$H/err"; rc=$?
kill $P5 2>/dev/null
grep -q "a bot without the lock" "$H/err" || { echo "rc=$rc ps: $(ps -o command= -p $P4)"; cat "$H/err"; }
[ $rc = 1 ] && grep -q "a bot without the lock may be running (pid $P4): stop it, then rerun" "$H/err" && [ "$(running "$AR/wb/.factory-bot")" = False ] && kill -0 $P4; ok "bot.pid names a live python process, no lock: stops, starts no second bot, kills nothing" $?
kill $P4 2>/dev/null

[ "$fail" = 0 ]
