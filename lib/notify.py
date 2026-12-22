"""Tell the owner when an item needs them (item 20). Loaded by path; stdlib only.

One interface: Notifier.send(event) -> None (raises on failure). BotNotifier (item 29) writes the area's outbox for the Discord
bot and is used for any area the bot serves (bot_area()); the rest of this note is the fallback kinds. Three kinds: DiscordNotifier (an HTTPS POST of
JSON to a Discord webhook, 5 s; the default for new setups), NtfyNotifier (an HTTPS POST to ntfy.sh, 5 s) and LogNotifier (appends to <factory home>/notify.log; what the tests use, chosen by
notify.json {"kind": "log"}, never by a flag or an environment variable).

The message is fixed fields only: "<site>: <item-id> <state> (<reason>). Next: <command>[ Record: <file>]" (site-run
tells after the run record is written, so the message names it; a usage limit's reset is a fixed UTC time). The site and item
names are checked, the state comes from a short list, the reason is a held-reason word; an item's title,
a record, anything an agent wrote never reaches a message (a field that does not look right becomes "?").

The config (notify.json: kind, topic) is read in ONE place, load(), found in ONE place, config_path().
Once per item, state and reason: tell() keeps <item home>/notified.json ("sending" before the send, "sent"
after it, under a lock), so a crash mid-send is sent again, never lost; clear() archives it when the item moves on.
A push that fails never fails or delays a run (5 s at most); a config that is wrong is reported to the caller; a lock
that cannot be opened is a problem() (stderr and <site>/notify-problems.jsonl, shown on the dashboard). retry_pending()
sends again what was left "sending" (site-run --all, each pass).
"""

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

STATES = ("held", "needs-approval", "amber-done", "time-limit", "unreadable", "test")
KINDS = ("discord", "ntfy", "log")
NTFY_URL = "https://ntfy.sh/"
BOT_API = "https://discord.com/api/v10"
TEXT_CHANNEL, CATEGORY = 0, 4  # Discord's channel types
NO_ACCESS = "code 50001"  # Discord: the bot cannot see that channel
CHANNELS = ("needs_you", "daily", "controls")  # a v1 site's kinds of messages, as its config's `discord` names them
TIMEOUT = 5
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
WORD = re.compile(r"[a-z][a-z-]{0,39}")
AREA_WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,39}")  # an area's own word for a core term (lib/recipe.py AREA_WORD)
WORDS = "words.json"  # <area>/.factory/words.json: {core term: area word}, display only (item 24a)
TOPIC = re.compile(r"[A-Za-z0-9_-]{16,64}")
WEBHOOK = re.compile(r"https://(?:discord|discordapp)\.com/api/webhooks/[0-9]{1,25}/[A-Za-z0-9_-]{1,200}")


class ConfigError(Exception):
    """notify.json is wrong (or missing). The message never holds the topic or the URL."""


class ConfigMissing(ConfigError):
    """There is no notify.json for this site: the alert goes to the site's own log, nowhere else."""


RECORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.(?:md|json)")
UNTIL = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")  # a usage limit's reset (lib/claude_result.py stamp)
LOGIN = "factory-login, then site-run --all"  # the area's own login


def latest_record(item_home):
    """Name of the newest run record in <item home>/runs (time, then run number), or "". Factory-written
    names only; the content is never read."""
    try:
        found = [(m.group(1), int(m.group(2) or 1), f) for f in os.listdir(Path(item_home) / "runs")
                 if (m := re.fullmatch(r".+-(\d{8}T\d{12}Z)(?:-run(\d+))?\.md", f))]  # fmt: skip
    except OSError:
        return ""
    return max(found)[2] if found else ""


@dataclass(frozen=True)
class Event:
    """`file` is a name relative to the item's own folder ("journal.json", "runs/<record>.md"): the one file to
    read. Commands are for the area folder (no area argument), never absolute (a phone message shows no local paths)."""

    site: str
    item: str
    state: str
    reason: str = ""
    file: str = ""
    until: str = ""  # held usage-limit: when the limit resets (UTC), else ""
    item_word: str = ""  # the area's word for "item" (display only), shown before the id

    def _file(self):
        parts = self.file.split("/")
        ok = 1 <= len(parts) <= 2 and all(RECORD.fullmatch(x) or (i == 0 and x == "runs" and len(parts) == 2) for i, x in enumerate(parts))
        return self.file if ok else ""

    def next_command(self):
        """What to type, from inside the area folder (27a's no-area form of each command): never a path."""
        item, f = self.item, self._file()
        here = "in the area folder: "
        if self.state == "needs-approval":
            return f"{here}site-approve {item}"
        if self.state == "amber-done":
            return "none"
        look = f".factory/items/{item}/{f or 'runs/'}"
        if self.state == "unreadable":
            return f"{here}read {look}"
        if self.state == "time-limit":
            return f"{here}read {look}, then site-run {item}"
        if self.state == "held" and self.reason == "usage-limit":
            return f"{here}site-run --all after {self.until if UNTIL.fullmatch(self.until) else 'the limit resets'}"
        if self.state == "held" and self.reason == "needs-login":
            return f"{here}{LOGIN}"
        if self.state == "held" and self.reason == "unclear":
            return f"{here}edit .factory/items/{item}/item.md, then site-run {item}"
        if self.state == "held" and self.reason == "needs-stage":  # an area's person stage (item 24b, lib/stages.py)
            return f"{here}site-approve {item} --stage, then site-run {item}"
        if self.state == "held" and self.reason == "needs-review":  # roles.checker: person (lib/roles.py)
            return f'{here}read .factory/items/{item}/review/, then site-verdict {item} pass (or send-back "<why>"), then site-run {item}'
        if self.state == "held" and self.reason == "needs-person":  # roles.builder: person
            return f"{here}commit on branch item-{item} in .factory/person/{item}, then site-run {item}"
        if self.state == "held" and self.reason == "pr-open":  # finish push-pr (lib/pushpr.py): the owner merges the PR
            return f"{here}review and merge its pull request; the next site-run marks it done (or site-run {item} now)"
        if self.state == "held" and self.reason == "pr-closed":
            return f"{here}reopen its pull request, then site-run {item}; or site-drop {item}"
        if self.state == "held" and self.reason == "scan-finding":  # nothing was pushed
            return f"{here}read {look}, then site-drop {item}"
        if self.state == "held" and self.reason == "stuck":
            return f"{here}read {look}, then site-run {item} or site-drop {item}"
        return "factory-dashboard"

    def text(self):
        """The one message. Fixed fields; anything that does not look like a name or a word is shown as ?."""
        if self.state == "test":
            return "agent-factory: test message. Nothing to do."
        site, item = (v if NAME.fullmatch(v) else "?" for v in (self.site, self.item))
        state = self.state if self.state in STATES else "?"
        reason = self.reason if WORD.fullmatch(self.reason) else "none"
        nxt = Event(site, item, state, reason, self.file, self.until).next_command()
        f = self._file() if item != "?" else ""
        rec = f" Record: .factory/items/{item}/{f}" if f.startswith("runs/") and f not in nxt else ""
        word = f"{self.item_word} " if AREA_WORD.fullmatch(self.item_word) else ""
        return f"{site}: {word}{item} {state} ({reason}). Next: {nxt}{rec}"


def home():
    return Path(os.environ.get("AGENT_FACTORY_HOME") or Path.home() / ".agent-factory")


def config_path(site_dir):
    """The one place that says where an area's notify config is: <area>/.factory/notify.json (site_dir is the area's
    state folder, lib/area.py state()). No fallback to the factory home or the plugin: an area with none logs locally."""
    return Path(site_dir) / "notify.json"


def log_path():
    return home() / "notify.log"


def load(path):
    """The one parser of notify.json: {"kind", "topic" or "url"}, mode 600. ConfigError otherwise (no topic in the text)."""
    try:
        st = os.stat(path)
        if st.st_mode & 0o077:
            raise ConfigError(f"{path} must be mode 600 (chmod 600 it)")
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigMissing(f"no notifications set up ({path} is missing): run factory-notify setup <site>") from None
    except (OSError, ValueError):
        raise ConfigError(f"{path} cannot be read as JSON") from None
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        raise ConfigError(f"{path}: kind must be one of {', '.join(KINDS)}")
    if data["kind"] == "ntfy" and not (isinstance(data.get("topic"), str) and TOPIC.fullmatch(data["topic"])):
        raise ConfigError(f"{path}: topic is missing or not a plain topic name")
    if data["kind"] == "discord" and not (isinstance(data.get("url"), str) and discord_url_ok(data["url"])):
        raise ConfigError(f"{path}: url is missing or not a https://discord.com/api/webhooks/<id>/<token> address")
    return data


def discord_url_ok(url):
    """The one check of a webhook address: https, discord.com or discordapp.com, /api/webhooks/<digits>/<token>,
    nothing else (no port, user, query or fragment: the whole string must match)."""
    return isinstance(url, str) and WEBHOOK.fullmatch(url) is not None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect is a failure, never a second host


def discord_call(method, url, payload, timeout=TIMEOUT, token=None):
    """The one HTTP call to Discord: a webhook, or with `token` the bot's API. A JSON body (None: no body), no redirects.
    Returns the response body (bytes). Raises OSError("discord push failed: <HTTP code, and Discord's, or error class>") on anything but 2xx;
    neither the URL nor the token is in the error. It does not check the URL (discord_url_ok does, when the config is loaded)."""
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "agent-factory"}
    if token:
        headers |= {"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (agent-factory, 1.0)"}
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    data = b""
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            why = None if 200 <= r.status < 300 else f"HTTP {r.status}"
            data = r.read(1_000_000) if not why else b""
    except urllib.error.HTTPError as e:
        why = f"HTTP {e.code}"
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            why += f", code {int(json.loads(e.read(1_000_000))['code'])}"  # Discord's own number for the reason
    except Exception as e:  # noqa: BLE001  the text of a URL error could hold the URL: keep only the class
        why = type(e).__name__
    if why:
        raise OSError(f"discord push failed: {why}") from None
    return data


def post_discord(url, text, timeout=TIMEOUT):
    """POST {"content": text, "allowed_mentions": {"parse": []}} (no pings)."""
    discord_call("POST", url, {"content": text, "allowed_mentions": {"parse": []}}, timeout)


class LogNotifier:
    def __init__(self, path):
        self.path = Path(path)

    def send(self, event):
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')} {event.text()}\n")


class NtfyNotifier:
    def __init__(self, topic):
        self.topic = topic

    def _post(self, event, box):
        try:
            req = urllib.request.Request(
                NTFY_URL + self.topic, data=event.text().encode("utf-8"),
                headers={"Title": "Agent Factory", "User-Agent": "agent-factory"}, method="POST")  # fmt: skip
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                box.append(None if 200 <= r.status < 300 else f"HTTP {r.status}")
        except urllib.error.HTTPError as e:
            box.append(f"HTTP {e.code}")
        except Exception as e:  # noqa: BLE001  the text of a URL error could hold the topic: keep only the class
            box.append(type(e).__name__)

    def send(self, event):
        """Bounded: a slow lookup that urllib's timeout does not cover is abandoned after TIMEOUT + 1 s."""
        box = []
        t = threading.Thread(target=self._post, args=(event, box), daemon=True)
        t.start()
        t.join(TIMEOUT + 1)
        if not box:
            raise TimeoutError("ntfy did not answer in time")
        if box[0]:
            raise OSError(f"ntfy push failed: {box[0]}")


class DiscordNotifier:
    def __init__(self, url):
        self.url = url

    def send(self, event):
        """Bounded like ntfy: abandoned after TIMEOUT + 1 s even if a lookup ignores the socket timeout."""
        box = []

        def run():
            try:
                post_discord(self.url, event.text())
                box.append(None)
            except Exception as e:  # noqa: BLE001
                box.append(e)

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(TIMEOUT + 1)
        if not box:
            raise TimeoutError("discord did not answer in time")
        if box[0]:
            raise box[0]


def bot_home(area=None):
    """The Discord bot's home (item 29): bot.json, areas.json, asks/. For an area (or a folder in it, or the site folder
    above it): the nearest .factory-bot/ folder walking up from the path (not above, nor in, $HOME: one bot per account
    folder), never one at or below the area's own top (the nearest folder holding .factory/id: a .factory-bot/ committed
    in the area's repo is not a bot home). A site folder that is itself a git repo keeps its .factory-bot/.
    Else FACTORY_BOT_HOME; else <factory home>/bot."""
    if area is not None:
        p, stop = Path(area).resolve(), Path.home().resolve()
        top = next((d for d in (p, *p.parents) if (d / ".factory" / "id").is_file()), None)
        for d in (p, *p.parents):
            if d == stop:
                break
            if top is not None and (d == top or top in d.parents):
                continue  # at or below the area's top: never a bot home
            if (d / ".factory-bot").is_dir():
                return d / ".factory-bot"
    return Path(os.environ.get("FACTORY_BOT_HOME") or home() / "bot")


def bot_lock(bot_home_dir):
    """Take the bot home's run lock (<bot home>/bot.lock, an flock held until the process ends) and write the pid in
    <bot home>/bot.pid. Returns the open file (keep it), or None when another bot already holds it: one bot per bot home."""
    d = Path(bot_home_dir)
    d.mkdir(parents=True, exist_ok=True)
    fh = open(d / "bot.lock", "a+")  # noqa: SIM115 - held for the life of the process
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    tmp = d / f".bot.pid.tmp{os.getpid()}"
    tmp.write_text(f"{os.getpid()}\n", encoding="utf-8")
    os.replace(tmp, d / "bot.pid")
    return fh


def bot_running(bot_home_dir):
    """True when a bot holds this bot home's run lock (it is alive; any process that is not the bot never holds it)."""
    lock = Path(bot_home_dir) / "bot.lock"
    if not lock.is_file():
        return False
    with open(lock, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
    return False


def bot_ready(area=None):
    """True when a bot has been set up for this area (bot.json exists; it is never read here)."""
    return (bot_home(area) / "bot.json").is_file()


def bot_areas(area=None):
    """The areas registered in the bot home that serves `area` (areas.json, a JSON list of strings); [] if none."""
    try:
        data = json.loads((bot_home(area) / "areas.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [x for x in data if isinstance(x, str)] if isinstance(data, list) else []


def bot_add(area):
    """Register an area with the bot home that serves it: its real path, once (atomic; safe to repeat). True when new."""
    path = str(Path(area).resolve())
    have = bot_areas(area)
    if path in have:
        return False
    d = bot_home(area)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".areas.json.tmp{secrets.token_hex(4)}"
    tmp.write_text(json.dumps([*have, path], indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, d / "areas.json")
    return True


def bot_channel_name(area):
    """The channel the bot makes for an area: its folder name, lowercase, letters, digits and dashes."""
    return re.sub(r"[^a-z0-9]+", "-", Path(area).name.lower()).strip("-")[:100] or "area"


def bot_area(site_dir):
    """True when the bot serves this area: it has .factory/discord.json (the bot made its channel) or it is registered."""
    site_dir = Path(site_dir)
    return (site_dir / "discord.json").is_file() or str(site_dir.parent.resolve()) in bot_areas(site_dir.parent)


class BotNotifier:
    """The bot is the channel: send() writes <area>/.factory/outbox/<time>.json; `factory-bot run` posts it to the
    area's channel and archives it in outbox/sent/. No network, no token."""

    def __init__(self, site_dir):
        self.outbox = Path(site_dir) / "outbox"

    def send(self, event):
        text = event if isinstance(event, str) else event.text()
        self.outbox.mkdir(parents=True, exist_ok=True)
        now = datetime.now(UTC)
        name = f"{now.strftime('%Y%m%dT%H%M%S%fZ')}-{secrets.token_hex(2)}.json"
        tmp = self.outbox / f".{name}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"text": text, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}, fh)
        os.replace(tmp, self.outbox / name)


def _plain(name):
    return re.sub(r"[-_\s]+", "", name).lower()


class SiteChannels:
    """The channels of one v1 site on the bot's Discord server, reached over HTTPS with the bot's token (bot/core.py load_config): no bot
    process has to run. `names` is the site config's `discord`: a category with one channel per kind of message (CHANNELS). Without it one
    channel, named after the org, gets them all. A channel is found by its name, whatever the case and dashes, and made when there is
    none. An old one is only ever moved. Make a new object for each tick: it asks Discord for the channels once."""

    _changing = threading.Lock()  # or two threads could both find a channel missing and make it

    def __init__(self, token, guild, org, names):
        self.token, self.guild, self.settings = token, guild, names or {}
        self.category = (names["category"] or org) if names else None
        self.names = {kind: names[kind] if names else bot_channel_name(org) for kind in CHANNELS}
        self._have = None  # the server's channels
        self.lacks = None  # what the bot was not allowed to do, and the permission it needs for that

    def _call(self, method, path, payload=None):
        return json.loads(discord_call(method, f"{BOT_API}{path}", payload, token=self.token))

    def _find(self, have, kind, name, category=None):
        """`category` None: anywhere. Else in it, or in none at all: a person dragged it out, and a second one would only confuse."""
        named = [c for c in have if c["type"] == kind and _plain(c["name"]) == _plain(name)]
        inside = [c for c in named if category in (None, c.get("parent_id"))]
        return next(iter(inside or [c for c in named if not c.get("parent_id")]), None)

    def _found_or_made(self, have, kind, name, category=None):
        found = self._find(have, kind, name, category)
        if not found:
            found = self._call("POST", f"/guilds/{self.guild}/channels", {"name": name, "type": kind, "parent_id": category})
            have.append(found)
            if kind == CATEGORY and name == self.category:  # to the top of the list, once: from then on people may arrange it
                rest = sorted(
                    (c for c in have if c["type"] == CATEGORY and c is not found), key=lambda c: (c.get("position", 0), int(c["id"]))
                )
                order = [{"id": c["id"], "position": i} for i, c in enumerate([found, *rest])]
                with contextlib.suppress(OSError):  # only its place in the list: no message waits for that, or goes elsewhere
                    discord_call("PATCH", f"{BOT_API}/guilds/{self.guild}/channels", order, token=self.token)
        return found["id"]

    def _refused(self, e, what):
        """Go on when Discord does not let the bot do this; any other error is raised."""
        if "HTTP 403" not in str(e):
            raise e
        permission = "View Channels" if NO_ACCESS in str(e) else "Manage Channels"
        self.lacks = f"The bot may not {what}. Give its role the permission {permission} (Server settings, Roles)."

    def _places(self, have, kind):
        """The ids to post to, the best first: the channel for this kind of message, or any other when the bot may not make that one."""
        name, category = self.names[kind], None
        try:
            category = self.category and self._found_or_made(have, CATEGORY, self.category)
            return [self._found_or_made(have, TEXT_CHANNEL, name, category)]
        except OSError as e:
            if not any(c["type"] == TEXT_CHANNEL for c in have):
                raise
            self._refused(e, "make its channels")
        others = sorted(
            (c for c in have if c["type"] == TEXT_CHANNEL),
            key=lambda c: (_plain(c["name"]) != _plain(name), c.get("parent_id") != category, c.get("position", 0)),
        )
        return [c["id"] for c in others]

    def places(self, kind):
        with self._changing:
            return self._places(self._list(), kind)

    def _list(self):
        if self._have is None:
            self._have = self._call("GET", f"/guilds/{self.guild}/channels")  # Discord answers this 10 times in a short while, then 429
        return self._have

    def tidy(self):
        """Make the channels that are missing, and move the old ones that the settings name into the archive."""
        with self._changing:
            have = self._list()
            ours = [self._places(have, kind)[0] for kind in CHANNELS]
            names = [_plain(n) for n in self.settings.get("archive") or []]
            old = [c for c in have if c["type"] != CATEGORY and _plain(c["name"]) in names and c["id"] not in ours]
            for c in old:
                try:
                    archive = self._found_or_made(have, CATEGORY, self.settings["archive_category"])
                    if c.get("parent_id") != archive:
                        self._call("PATCH", f"/channels/{c['id']}", {"parent_id": archive})
                except OSError as e:
                    self._refused(e, f"move the channel {c['name']} into the archive")

    def send(self, kind, text, key, ping=None, components=None):
        """Post `text`, with buttons when `components` has them, and return the message. `key` names the message: Discord drops a second one with the same key within a few minutes, so a retry
        after a lost answer is not seen twice. `ping`: the id of the user to mention; nothing in the text can ping anyone."""
        message = {
            "content": f"<@{ping}> {text}" if ping else text,
            "allowed_mentions": {"users": [str(ping)]} if ping else {"parse": []},
            "nonce": hashlib.sha256(key.encode("utf-8")).hexdigest()[:24],
            "enforce_nonce": True,
            "components": components or [],
        }
        *others, last = self.places(kind)
        for place in others:
            try:
                return self._call("POST", f"/channels/{place}/messages", message)
            except OSError as e:
                if "HTTP 403" not in str(e):
                    raise
        return self._call("POST", f"/channels/{last}/messages", message)


def notifier(cfg):
    if cfg["kind"] == "discord":
        return DiscordNotifier(cfg["url"])
    return NtfyNotifier(cfg["topic"]) if cfg["kind"] == "ntfy" else LogNotifier(log_path())


def _read_marker(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_marker(path, data):
    tmp = Path(path).with_name(f".notified.{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def clear(item_home):
    """The item moves on (run again, resumed): keep the old marker aside (archive, never delete) so its next
    state, even the same one, is told again."""
    p = Path(item_home) / "notified.json"
    try:
        if os.path.lexists(p):
            os.rename(p, p.with_name(f"notified-cleared-{time.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(2)}.json"))
    except OSError:
        pass


def problem(site_dir, item, what):
    """A notify problem a person must see: printed to stderr and kept in <site>/notify-problems.jsonl (the dashboard
    shows the last ones, lib/review_queue.py). Never raises."""
    print(f"site-run: notify: {item}: {what}", file=sys.stderr)
    with contextlib.suppress(OSError), open(Path(site_dir) / "notify-problems.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "item": item, "problem": what}) + "\n")


def problems(site_dir, n=5):
    """The last n notify problems of an area (time, item, problem), oldest first; unreadable lines are skipped."""
    try:
        lines = (Path(site_dir) / "notify-problems.jsonl").read_text(encoding="utf-8").splitlines()[-n:]
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for ln in lines:
        with contextlib.suppress(ValueError):
            d = json.loads(ln)
            if isinstance(d, dict):
                out.append({k: str(d.get(k, ""))[:200] for k in ("time", "item", "problem")})
    return out


def tell(site_dir, item_home, site, item, state, reason="", file="", until=""):
    """Send the event once per item, state and reason. A config problem is printed to stderr (the run goes on);
    a push or log failure is kept in the marker and never raised. file: the run record ("runs/<name>.md"), named
    in the message; until: a usage limit's reset. A lock that cannot be opened is a problem() (never silent).
    <item home>/notified.json {"key", "status"} is written "sending" BEFORE the send and "sent" AFTER it, under
    a lock (one teller at a time, a crash frees it): a kill mid-send leaves "sending", which the next call
    sends again. A duplicate after a crash is fine; a lost message is not."""
    if state == "held" and reason == "needs-approval":
        state = reason  # a held item waiting for a person has its own state (and its own approve command)
    reason = reason if WORD.fullmatch(reason) else "none"
    try:
        if bot_area(site_dir):  # the bot is the channel; the webhook (notify.json) is only the fallback for areas with no bot
            cfg = {"kind": "bot"}
        else:
            cfg = load(config_path(site_dir))
    except ConfigMissing as e:  # no hook for this area: log the alert in the area, say so, look nowhere else
        print(f"site-run: notify: {e}; the alert is written to {Path(site_dir) / 'notify.log'}", file=sys.stderr)
        cfg = {"kind": "local"}
    except ConfigError as e:
        print(f"site-run: notify: {e}", file=sys.stderr)
        return
    key, marker = f"{state}:{reason}", Path(item_home) / "notified.json"
    try:
        lock = os.open(Path(item_home) / "notified.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        lock = None
        problem(site_dir, item, f"cannot open notified.lock ({type(e).__name__}): the {key} alert was NOT sent")
    try:
        if lock is None:
            return
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return  # another process is telling this item right now
        old = _read_marker(marker)
        if old.get("key") == key and old.get("status") == "sent" and old.get("kind") == cfg["kind"]:
            return
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            keep = {"key": key, "time": stamp, "kind": cfg["kind"], "file": file, "until": until}
            _write_marker(marker, {**keep, "status": "sending"})
            ev = Event(site, item, state, reason, file, until, item_word=area_words(site_dir).get("item", ""))
            (
                LogNotifier(Path(site_dir) / "notify.log")
                if cfg["kind"] == "local"
                else BotNotifier(site_dir)
                if cfg["kind"] == "bot"
                else notifier(cfg)
            ).send(ev)
            _write_marker(marker, {**keep, "status": "sent"})
        except Exception as e:  # noqa: BLE001  never fail a run; "sending" stays, so a later call tries again
            with contextlib.suppress(OSError):
                _write_marker(marker, {**keep, "status": "sending", "failed": type(e).__name__})
    finally:
        if lock is not None:
            os.close(lock)


def retry_pending(site_dir, site):
    """Send again every alert of the area left "sending" (killed mid-send, or the push failed): site-run --all
    calls it each pass. The marker's own key, record and reset are used; nothing else is read."""
    for m in sorted(Path(site_dir).glob("items/*/notified.json")):
        d = _read_marker(m)
        state, _, reason = str(d.get("key", "")).partition(":")
        if d.get("status") == "sending" and state in STATES:
            tell(site_dir, m.parent, site, m.parent.name, state, reason, str(d.get("file") or ""), str(d.get("until") or ""))


def save_words(site_dir, words):
    """Write the area's words (from the approved site file, lib/kinds.py recipe_words) for display: atomic (a temp
    file, then a rename), so a kill leaves the old file or the new one. Display only: a failure never fails a run."""
    tmp = Path(site_dir) / f".{WORDS}.{secrets.token_hex(4)}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(words, fh, sort_keys=True)
        os.replace(tmp, Path(site_dir) / WORDS)
    except OSError as e:
        with contextlib.suppress(OSError):
            tmp.unlink()
        print(f"site-run: words: {type(e).__name__}", file=sys.stderr)


def area_words(site_dir):
    """The one reader of words.json: {core term: area word}, only entries that look right; {} if it is missing or
    cannot be read (then the core words show). Never raises."""
    try:
        d = json.loads((Path(site_dir) / WORDS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and WORD.fullmatch(k) and isinstance(v, str) and AREA_WORD.fullmatch(v)}


def word(words, term):
    """The area's word for a core term, else the core term."""
    return words.get(term) or term


_board_fails = 0  # consecutive failed board refreshes in this process: after 2, none for the rest of the run


def refresh_board(site_dir, final=False):
    """Refresh the area's Discord board (lib/board.py), if its hook is a Discord one. Never raises or fails a run.
    final: the end of a run (waits out the rate window, at most 15 s, so the board shows the final state)."""
    global _board_fails
    if _board_fails >= 2:
        return
    try:
        spec = importlib.util.spec_from_file_location("_board", Path(__file__).resolve().parent / "board.py")
        board = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(board)
        result = board.refresh(site_dir, final=final)
        _board_fails = _board_fails + 1 if result == "failed" else 0
    except Exception as e:  # noqa: BLE001
        _board_fails += 1
        print(f"site-run: board: {type(e).__name__}", file=sys.stderr)


def setup(path):
    """Make the config with a random 128-bit topic, mode 600. Never overwrites: FileExistsError if it is there."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    topic = secrets.token_urlsafe(16)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"kind": "ntfy", "topic": topic}, fh)
        fh.write("\n")
    return topic


def setup_discord(url, path):
    """Make the config for a Discord webhook, mode 600. ValueError (no URL in the text) if the address is not a
    discord webhook; FileExistsError if the file is there; a symlink in its place is refused (O_NOFOLLOW)."""
    if not discord_url_ok(url):
        raise ValueError("not a https://discord.com/api/webhooks/<id>/<token> address")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"kind": "discord", "url": url}, fh)
        fh.write("\n")
