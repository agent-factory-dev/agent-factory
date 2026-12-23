"""What the Discord bot of the v1 loop needs besides its connection (gateway.py): its settings, its invite link and safe text.

The bot home and the calls to Discord are in lib/notify.py. Standard library only.
"""

import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

from lib import notify


class ConfigError(Exception):
    """Config problem; the message never holds the token."""


# ---- files: atomic, mode 600 ----


def write_json_600(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


# ---- bot.json ----


@dataclass(frozen=True)
class Config:
    token: str
    guild: int | None = None
    owner: int | None = None

    def __repr__(self):
        return f"Config(guild={self.guild}, owner={self.owner}, token=<hidden>)"


def config_path():
    return notify.bot_home() / "bot.json"


def load_config():
    p = config_path()
    try:
        mode = p.stat().st_mode & 0o777
        if mode & 0o077:
            raise ConfigError(f"{p} must be mode 600 (is {mode:o}): chmod 600 it")
        d = json.loads(p.read_text())
        token = str(d["token"]).strip()
        if not token:
            raise ValueError
        return Config(token, *(int(d[k]) if d.get(k) is not None else None for k in ("guild", "owner")))
    except FileNotFoundError:
        raise ConfigError(f"no {p}: run  factory-bot setup --guild <id> --owner <id>") from None
    except (ValueError, KeyError, TypeError):
        raise ConfigError(f"{p} is not valid (needs a token; guild and owner are numbers if given)") from None


def save_config(token, guild, owner):
    write_json_600(config_path(), {"token": token, "guild": guild, "owner": owner})


# ---- the invite link ----

# Manage Channels, View Channels, Send Messages, Manage Messages (pinning), Read Message History, Create Public Threads, Send
# Messages in Threads.
PIN_MESSAGES = 1 << 51  # Discord split pinning out of Manage Messages
PERMISSIONS = 309237722128 | PIN_MESSAGES


def invite_url(app_id):
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&permissions={PERMISSIONS}&scope=bot%20applications.commands"


# ---- text ----


def escape(text):
    """Agent text as inert data: no mentions, no markdown, no links unfurled."""
    text = text.replace("@", "@\u200b").replace("<", "<\u200b")
    return re.sub(r"([\\`*_~|>\[\]()#-])", r"\\\1", text)
