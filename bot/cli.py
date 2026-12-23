"""factory-bot: the commands behind bin/factory-bot. Nothing here prints the token."""

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request

from bot import core

CLICKS = """Do these once (the token is never shown or saved anywhere else):
1. Open discord.com/developers/applications
2. New Application, name it, Create
3. Bot (left menu)
4. Reset Token, Yes, Copy"""
API = "https://discord.com/api/v10/oauth2/applications/@me"


def cmd_setup(a):
    if core.config_path().exists() and not a.replace:
        return f"{core.config_path()} is already there: add --replace to make it again"
    if not sys.stdin.isatty():
        again = "--replace " if a.replace else ""
        return f"no terminal to type the token in. Run this yourself:  factory-bot setup {again}--guild {a.guild} --owner {a.owner}"
    print(CLICKS)
    token = getpass.getpass("5. Bot token (hidden): ").strip()
    if not token:
        return "no token given"
    core.save_config(token, a.guild, a.owner)
    print(f"saved {core.config_path()} (mode 600)")
    found, why = app_id(token)
    print(
        "6. Open this link, pick the server, Authorize:\n" + core.invite_url(found) if found else f"6. {why}; then run  factory-bot invite"
    )


def app_id(token):
    """The bot's application id, asked of Discord with the token in a header (never printed). Returns (id, why): why is
    a short reason when it failed."""
    req = urllib.request.Request(API, headers={"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (agent-factory, 0.1)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return int(json.load(r)["id"]), ""
    except urllib.error.HTTPError as e:
        return None, f"Discord refused the token (HTTP {e.code}): run  factory-bot setup  again with --replace and a fresh one"
    except Exception as e:  # noqa: BLE001 - the class only, never the text
        return None, f"could not ask Discord ({type(e).__name__})"


def cmd_invite(_):
    try:
        cfg = core.load_config()
    except core.ConfigError as e:
        return str(e)
    found, why = app_id(cfg.token)
    if why:
        return why
    print(core.invite_url(found))


def main(argv=None):
    p = argparse.ArgumentParser(prog="factory-bot")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--guild", type=int, required=True, help="the server id")
    s.add_argument("--owner", type=int, required=True, help="your user id: the only one who may press the buttons")
    s.add_argument("--replace", action="store_true")
    sub.add_parser("invite")
    a = p.parse_args(argv)
    why = {"setup": cmd_setup, "invite": cmd_invite}[a.cmd](a)
    if why:
        print(f"factory-bot: {why}", file=sys.stderr)
        return 1
    return 0
