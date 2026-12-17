"""Tell the owner when an item needs them (item 20). Loaded by path; stdlib only.

One interface: Notifier.send(event) -> None (raises on failure). Two kinds: NtfyNotifier (an HTTPS POST to
ntfy.sh, 5 s) and LogNotifier (appends to <factory home>/notify.log; what the tests use, chosen by
notify.json {"kind": "log"}, never by a flag or an environment variable).

The message is fixed fields only: "<site>: <item-id> <state> (<reason>). Next: <command>". The site and item
names are checked, the state comes from a short list, the reason is a held-reason word; an item's title,
a record, anything an agent wrote never reaches a message (a field that does not look right becomes "?").

The config (notify.json: kind, topic) is read in ONE place, load(), found in ONE place, config_path().
Once per item and state: tell() claims <item home>/notified-<state>.json with O_EXCL (two runs cannot both
win; a failed push renames the claim to notified-<state>-failed-<time>.json so a later run tries again).
A push that fails never fails or delays a run (5 s at most); a config that is wrong is reported to the caller.
"""

import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

STATES = ("held", "needs-approval", "amber-done", "time-limit", "test")
KINDS = ("ntfy", "log")
NTFY_URL = "https://ntfy.sh/"
TIMEOUT = 5
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
WORD = re.compile(r"[a-z][a-z-]{0,39}")
TOPIC = re.compile(r"[A-Za-z0-9_-]{16,64}")


class ConfigError(Exception):
    """notify.json is wrong (or missing). The message never holds the topic."""


@dataclass(frozen=True)
class Event:
    site: str
    item: str
    state: str
    reason: str = ""

    def next_command(self):
        if self.state == "needs-approval":
            return f"site-approve {self.site} {self.item}"
        if self.state == "amber-done":
            return "none"
        return "factory-dashboard"

    def text(self):
        """The one message. Fixed fields; anything that does not look like a name or a word is shown as ?."""
        if self.state == "test":
            return "agent-factory: test message. Nothing to do."
        site, item = (v if NAME.fullmatch(v) else "?" for v in (self.site, self.item))
        state = self.state if self.state in STATES else "?"
        reason = self.reason if WORD.fullmatch(self.reason) else "none"
        nxt = Event(site, item, state).next_command()
        return f"{site}: {item} {state} ({reason}). Next: {nxt}"


def home():
    return Path(os.environ.get("AGENT_FACTORY_HOME") or Path.home() / ".agent-factory")


def config_path(site_dir=None):
    """The one place that says where the notify config is: <site_dir>/notify.json if it is there, else the
    factory's (the area's own state folder will replace the site folder here, item 27a)."""
    if site_dir is not None and os.path.lexists(Path(site_dir) / "notify.json"):
        return Path(site_dir) / "notify.json"
    return home() / "notify.json"


def log_path():
    return home() / "notify.log"


def load(path):
    """The one parser of notify.json: {"kind", "topic"}, mode 600. ConfigError otherwise (no topic in the text)."""
    try:
        st = os.stat(path)
        if st.st_mode & 0o077:
            raise ConfigError(f"{path} must be mode 600 (chmod 600 it)")
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"no notifications set up ({path} is missing): run factory-notify setup") from None
    except (OSError, ValueError):
        raise ConfigError(f"{path} cannot be read as JSON") from None
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        raise ConfigError(f"{path}: kind must be one of {', '.join(KINDS)}")
    if data["kind"] == "ntfy" and not (isinstance(data.get("topic"), str) and TOPIC.fullmatch(data["topic"])):
        raise ConfigError(f"{path}: topic is missing or not a plain topic name")
    return data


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


def notifier(cfg):
    return NtfyNotifier(cfg["topic"]) if cfg["kind"] == "ntfy" else LogNotifier(log_path())


def tell(site_dir, item_home, site, item, state, reason=""):
    """Send the event once per item and state. Returns "" or one line about a notifier CONFIG problem (the
    caller prints it); a push or log failure is kept in the item's home and never raised."""
    if state == "held" and reason == "needs-approval":
        state = reason  # a held item waiting for a person has its own state (and its own approve command)
    try:
        cfg = load(config_path(site_dir))
    except ConfigError as e:
        return f"notify: {e}"
    claim = Path(item_home) / f"notified-{state}.json"
    try:
        fd = os.open(claim, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return ""  # already told (or another run is telling right now)
    except OSError:
        return ""  # no item home to keep the claim in: nothing is sent twice by guessing; stay quiet
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"state": state, "time": stamp, "kind": cfg["kind"]}, fh)
        notifier(cfg).send(Event(site, item, state, reason))
    except Exception as e:  # noqa: BLE001  never fail a run; the claim is kept aside so a later run retries
        why = type(e).__name__
        try:
            failed = claim.with_name(f"notified-{state}-failed-{time.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(2)}.json")
            claim.write_text(json.dumps({"state": state, "time": stamp, "failed": why}), encoding="utf-8")
            os.rename(claim, failed)
        except OSError:
            pass
    return ""


def setup(path=None):
    """Make the config with a random 128-bit topic, mode 600. Never overwrites: FileExistsError if it is there."""
    path = Path(path) if path else home() / "notify.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    topic = secrets.token_urlsafe(16)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"kind": "ntfy", "topic": topic}, fh)
        fh.write("\n")
    return topic
