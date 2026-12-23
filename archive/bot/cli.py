"""factory-bot: the commands behind bin/factory-bot. Nothing here prints the token."""

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import core

PERMISSIONS, invite_url = core.PERMISSIONS, core.invite_url
CLICKS = """Do these once (the token is never shown or saved anywhere else):
1. Open discord.com/developers/applications
2. New Application, name it, Create
3. Bot (left menu)
4. Reset Token, Yes, Copy
5. Message Content Intent: on, Save Changes"""
API = "https://discord.com/api/v10/oauth2/applications/@me"


def cmd_setup(a):
    if core.config_path().exists() and not a.replace:
        return f"{core.config_path()} is already there: add --replace to make it again"
    if not sys.stdin.isatty():
        ids = "".join(f" --{k} {v}" for k, v in (("guild", a.guild), ("owner", a.owner)) if v is not None)
        return f"no terminal to type the token in. Run this yourself:  factory-bot setup{ids}"
    print(CLICKS)
    token = getpass.getpass("6. Bot token (hidden): ").strip()
    if not token:
        return "no token given"
    core.save_config(token, a.guild, a.owner)
    print(f"saved {core.config_path()} (mode 600)")
    found, why = app_id(token)
    print(
        "7. Open this link, pick the server, Authorize:\n" + core.invite_url(found) if found else f"7. {why}; then run  factory-bot invite"
    )


def cmd_import(a):
    old = Path(a.path)
    try:
        d = json.loads(old.read_text())
        token = str(d["token"]).strip()
        guild, owner = (int(d[k]) if d.get(k) is not None else None for k in ("guild", "owner"))
        if not token:
            raise ValueError
    except OSError:
        return f"cannot read {old}"
    except (ValueError, KeyError, TypeError):
        return f"{old} is not a bot config (needs a token)"
    if core.config_path().exists() and not a.replace:
        return f"{core.config_path()} is already there: add --replace to overwrite it"
    core.save_config(token, guild, owner)
    print(f"imported into {core.config_path()} (mode 600); {old} was left in place")


def cmd_add(a):
    area = Path(a.area).resolve()
    if not (area / ".factory" / "id").is_file():
        return f"{area} is not an area: make it one with  site-new {area}"
    core.START = area  # the bot home that serves this area, the same one site-new finds
    print(f"{'registered' if core.add_area(area) else 'already registered'}: {area}")


def app_id(token):
    """The bot's application id, asked of Discord with the token in a header (never printed). Returns (id, why): why is
    a short reason when it failed."""
    req = urllib.request.Request(API, headers={"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (agent-factory, 0.1)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return int(json.load(r)["id"]), ""
    except urllib.error.HTTPError as e:
        return None, f"Discord refused the token (HTTP {e.code}): run  factory-bot setup --replace  with a fresh one"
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


def cmd_run(_):
    try:
        cfg = core.load_config()
    except core.ConfigError as e:
        return str(e)
    notify = core.lib("notify")
    held = notify.bot_lock(core.bot_home())  # one bot per bot home, held (flock) until this process ends
    if held is None:
        return f"a bot is already running for {core.bot_home()} (one per bot home): not starting a second"
    import discordio

    discordio.run(cfg)
    held.close()


def main(argv=None, start=None):
    p = argparse.ArgumentParser(prog="factory-bot")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--guild", type=int, help="the server id; left out: the one server the bot has joined")
    s.add_argument("--owner", type=int, help="your user id; left out: the server's owner")
    s.add_argument("--replace", action="store_true")
    i = sub.add_parser("import")
    i.add_argument("path")
    i.add_argument("--replace", action="store_true")
    sub.add_parser("add").add_argument("area")
    sub.add_parser("invite")
    sub.add_parser("run")
    a = p.parse_args(argv)
    core.START = start  # the real entry passes the current folder: the nearest .factory-bot/ above it is the bot home
    try:
        why = {"setup": cmd_setup, "import": cmd_import, "add": cmd_add, "invite": cmd_invite, "run": cmd_run}[a.cmd](a)
    finally:
        core.START = None
    if why:
        print(f"factory-bot: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(start=Path.cwd()))
