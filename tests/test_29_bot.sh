#!/usr/bin/env bash
# Item 29: the stdlib parts of the Discord bot channel. BotNotifier (lib/notify.py) writes the area's outbox; site-new
# registers the area with the bot when a bot home with bot.json exists, and does not when there is none. No network,
# no Discord, no token (bot.json here holds a fake one). The bot itself is tested in bot/tests (pytest).
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-29.XXXXXX")" && pwd -P)" || { echo "no temp dir"; exit 1; }
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "${T:?}"' EXIT
export AGENT_FACTORY_HOME="$T/home"
unset FACTORY_BOT_HOME
export HOME="$T"  # the search for a .factory-bot/ folder stops at $HOME: nothing above the temp folder is looked at
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
mkdir -p "$T/areas/My-Project" "$T/areas/second"; printf '# x\n' > "$T/areas/My-Project/README.md"; printf '# y\n' > "$T/areas/second/README.md"
A="$T/areas/My-Project"; B="$T/areas/second"
BH="$T/areas/.factory-bot"  # the nearest .factory-bot/ above both areas (made below)
DEFAULT="$AGENT_FACTORY_HOME/bot"

# ---- no bot home: site-new registers nothing and prints no Discord line
bin/site-new "$A" >"$T/o1" 2>&1; ok "site-new (no bot home)" $?
! grep -q "Discord" "$T/o1" && [ ! -e "$BH" ] && [ ! -e "$DEFAULT" ]; ok "no bot home: no Discord line, nothing made" $?

# ---- a bot home (.factory-bot/ above the areas) with bot.json (a fake token that must never be echoed): site-new registers the area
mkdir -p "$BH"; printf '{"token": "FAKE-TOKEN-never-shown"}\n' > "$BH/bot.json"; chmod 600 "$BH/bot.json"
bin/site-new "$B" >"$T/o2" 2>&1; ok "site-new (bot home exists)" $?
grep -q "^Discord: the bot will make #second within a minute$" "$T/o2"; ok "one line: Discord: the bot will make #second within a minute" $?
! grep -q "FAKE-TOKEN" "$T/o2"; ok "the token is not printed" $?
python3 -I - "$BH/areas.json" "$B" <<'PY'
import json, os, sys
a = json.load(open(sys.argv[1]))
assert a == [os.path.realpath(sys.argv[2])], a
PY
ok "areas.json holds the area's path, only" $?
bin/site-new "$B" >"$T/o3" 2>&1
python3 -I -c 'import json,sys; assert len(json.load(open(sys.argv[1]))) == 1' "$BH/areas.json"; ok "site-new again: registered once (idempotent)" $?

[ ! -e "$DEFAULT/areas.json" ]; ok "the default home was not used: the nearest .factory-bot/ above the area wins" $?

# ---- BotNotifier: a registered area's alert is an outbox file; the log and the webhook are not used
S="$B/.factory"
python3 -I - "$ROOT" "$S" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
import pathlib; assert n.bot_area(sys.argv[2]) and n.bot_ready(pathlib.Path(sys.argv[2]).parent)
n.BotNotifier(sys.argv[2]).send(n.Event("second", "item-1", "held", "unclear"))
PY
ok "BotNotifier.send" $?
set -- "$S"/outbox/*.json
[ $# = 1 ] && [ "$(python3 -I -c 'import json,sys,os; d=json.load(open(sys.argv[1])); print(d["text"].startswith("second: item-1 held (unclear). Next:"), oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$1")" = "True 0o600" ]; ok "one outbox file, the event text, mode 600" $?
[ ! -e "$S/notify.log" ] && ! ls "$S"/outbox/.*.tmp >/dev/null 2>&1; ok "no log line, no temp file left" $?

# ---- tell(): an area the bot serves writes the outbox, even with no notify.json (and a held item, via the real path)
python3 -I - "$ROOT" "$S" <<'PY'
import importlib.util, pathlib, sys, tempfile
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
site = pathlib.Path(sys.argv[2]); item = site / "items" / "i2"; item.mkdir(parents=True)
n.tell(site, item, "second", "i2", "held", "unclear")
PY
[ "$(ls "$S"/outbox/*.json | wc -l | tr -d ' ')" = 2 ] && [ ! -e "$S/notify.log" ]; ok "tell() on a bot area writes a second outbox file (once per item and state)" $?

# ---- an area that is not registered and has no discord.json keeps the old path (log)
python3 -I - "$ROOT" "$A/.factory" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
assert not n.bot_area(sys.argv[2])
PY
ok "an unregistered area is not a bot area" $?
[ ! -d "$A/.factory/outbox" ]; ok "and has no outbox" $?

# ---- live bug 2026-12-18: the wall check's throwaway probe areas registered with the bot (they would get channels)
mkdir -p "$T/areas/tmp"; TMPDIR="$T/areas/tmp" bin/site-check-wall "$B" >/dev/null 2>&1  # full check: it makes a probe area, here under the bot home
python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1])); assert a == [sys.argv[2]], a' "$BH/areas.json" "$(cd "$B" && pwd -P)"; ok "a wall check registers no probe area with the bot" $?
FACTORY_NO_BOT=1 bin/site-new "$A" >/dev/null 2>&1
python3 -I -c 'import json,sys; assert len(json.load(open(sys.argv[1]))) == 1' "$BH/areas.json"; ok "FACTORY_NO_BOT=1: site-new registers nothing" $?
[ "$fail" = 0 ]
