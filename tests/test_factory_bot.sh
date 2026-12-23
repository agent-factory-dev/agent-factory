#!/usr/bin/env bash
# `factory-bot setup` and `invite`, and the bot's settings file: the token is typed hidden, saved with mode 600 and never shown. The bot
# itself runs in the loop (tests/factory/test_bot.py). No network: the one call to Discord is replaced.
set -u
cd "$(dirname "$0")/.."
exec python3 -I - "$(pwd -P)" <<'PY'
import contextlib, io, json, os, pathlib, subprocess, sys, tempfile
from unittest import mock

root = pathlib.Path(sys.argv[1]); sys.path.insert(0, str(root))
from bot import cli, core

TOKEN = "fake-token"
fail = 0


def ok(name, good):
    global fail
    print(("ok   " if good else "FAIL ") + name)
    fail |= not good


def call(*argv, tty=True, app=(42, "")):
    """(exit code, everything printed)"""
    said = io.StringIO()
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said), mock.patch("sys.stdin", mock.Mock(isatty=lambda: tty)), \
         mock.patch("getpass.getpass", lambda prompt: TOKEN + "\n"), mock.patch.object(cli, "app_id", lambda token: app):
        try:
            code = cli.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, said.getvalue()


def refused():
    try:
        core.load_config()
    except core.ConfigError as e:
        return str(e)


with tempfile.TemporaryDirectory() as tmp:
    home = pathlib.Path(tmp) / "bot"; file = home / "bot.json"
    os.environ["FACTORY_BOT_HOME"] = str(home)
    IDS = ("--guild", "5", "--owner", "6")
    ok("no settings yet: the message names the command", "factory-bot setup --guild" in refused())
    ok("setup without the server and the owner is refused", call("setup")[0] == 2 and call("setup", "--guild", "5")[0] == 2)
    code, said = call("setup", *IDS, tty=False)
    ok("no terminal: it prints the command to run", code == 1 and "factory-bot setup --guild 5 --owner 6" in said and not file.exists())
    code, said = call("setup", *IDS)
    ok("setup saves the settings with mode 600", code == 0 and json.loads(file.read_text()) == {"token": TOKEN, "guild": 5, "owner": 6}
       and file.stat().st_mode & 0o777 == 0o600)
    ok("...numbers its steps 1 to 6 and ends with the invite link", [x[:2] for x in said.splitlines() if x[:1].isdigit()] == ["1.", "2.", "3.", "4.", "6."]
       and "client_id=42" in said)
    ok("...and never shows the token", TOKEN not in said and TOKEN not in repr(core.load_config()))
    ok("a second setup needs --replace", call("setup", *IDS)[0] == 1 and call("setup", *IDS, "--replace")[0] == 0)
    code, said = call("invite")
    asks = int(said.split("permissions=")[1].split("&")[0]) if code == 0 else 0
    ok("invite prints the link, with Manage Channels, View, Send and Read History", all(asks >> bit & 1 for bit in (4, 10, 11, 16)))
    ok("invite: a refused token is said, not shown", call("invite", app=(None, "Discord refused the token"))[0] == 1)
    file.chmod(0o644)
    ok("settings that others can read are refused, without the token", "mode 600" in refused() and TOKEN not in refused())
    file.chmod(0o600); file.write_text(json.dumps({"tokn": TOKEN}))
    ok("settings without a token are refused, without showing them", "not valid" in refused() and TOKEN not in refused())
    r = subprocess.run([sys.executable, "-I", str(root / "bin/factory-bot"), "invite"], check=False, capture_output=True, text=True, cwd="/")
    ok("bin/factory-bot runs from any folder", r.returncode == 1 and r.stderr.startswith("factory-bot: "))
sys.exit(fail)
PY
