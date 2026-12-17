"""The Discord board (item 23d): one view-only message per area, edited in place. Loaded by path; stdlib only.

The area's own webhook (the hook of its own config, kind discord) posts the board once into its channel; the message id
is kept in <area>/.factory/board.json (mode 600; no address in it) and every refresh edits that message (PATCH).
A message that was deleted (404) is posted again. Lanes: Queued, Building, Checking, Held (reason and next
command), Done (last DONE_N). What it shows comes from ONE reader, lib/review_queue.py site_state(): item ids and
fixed words only (never a title or agent text). Nothing is read back from Discord except the id of a message
it just posted. A refresh is rate-limited (MIN_SECONDS per area; an unchanged board is not sent) and never raises:
a failure is reported by error type only, the address never.
"""

import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path

MIN_SECONDS = 15
DONE_N = 5
PER_LANE = 12
LIMIT = 1900  # Discord's message limit is 2000 characters


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_bd_{name}", Path(__file__).resolve().parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


notify, review_queue, area = _load("notify"), _load("review_queue"), _load("area")


def render(label, state):
    """The board text from review_queue.site_state(): ids (plain names or ?), fixed words, next commands."""
    name = lambda v: v if notify.NAME.fullmatch(str(v)) else "?"
    ids = lambda xs: (
        ", ".join(name(x) for x in xs[:PER_LANE]) + (f" +{len(xs) - PER_LANE} more" if len(xs) > PER_LANE else "") if xs else "-"
    )
    lanes = state["lanes"]
    held = [f"{name(r['item'])} ({r['reason'] if notify.WORD.fullmatch(r['reason']) else '?'}): {r['command']}" for r in state["waiting"]]
    lines = [
        f"Board: {name(label)}",
        f"Queued: {ids(lanes['queued'])}",
        f"Building: {ids(lanes['building'])}",
        f"Checking: {ids(lanes['checking'])}",
        "Held: " + ("-" if not held else ""),
        *[f"  {h}" for h in held[:PER_LANE]],
        *([f"  +{len(held) - PER_LANE} more"] if len(held) > PER_LANE else []),
        f"Done: {ids(lanes['done'][:DONE_N])}",
    ]
    return "\n".join(lines)[:LIMIT]


def _bounded(fn):
    """Run fn in a thread; abandoned after TIMEOUT + 1 s (a slow lookup the socket timeout does not cover)."""
    box = []

    def run():
        try:
            box.append((fn(), None))
        except Exception as e:  # noqa: BLE001
            box.append((None, e))

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(notify.TIMEOUT + 1)
    if not box:
        raise TimeoutError("discord did not answer in time")
    if box[0][1]:
        raise box[0][1]
    return box[0][0]


def _read(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, data):
    tmp = Path(path).with_name(f".board.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def refresh(site_dir, url=None, now=None, min_seconds=MIN_SECONDS):
    """Post or edit the area's board. Returns "posted", "edited", "same", "limited", or "off" (no Discord hook).
    `url` overrides the configured address (tests, against a server on 127.0.0.1)."""
    site_dir, now = Path(site_dir), time.time() if now is None else now
    if url is None:
        try:
            cfg = notify.load(notify.config_path(site_dir))
        except notify.ConfigError:
            return "off"
        if cfg["kind"] != "discord":
            return "off"
        url = cfg["url"]
    path = site_dir / "board.json"
    rec = _read(path)
    text = render(area.label(site_dir.parent), review_queue.site_state(area.label(site_dir.parent), site_dir))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    mid = rec.get("message_id") if isinstance(rec.get("message_id"), str) and rec["message_id"].isdigit() else None
    if mid and rec.get("hash") == digest:
        return "same"
    if mid and now - float(rec.get("time") or 0) < min_seconds:
        return "limited"  # a later refresh (the next stage change) shows it
    body = {"content": text, "allowed_mentions": {"parse": []}}
    result = None
    try:
        if mid:
            try:
                _bounded(lambda: notify.discord_call("PATCH", f"{url}/messages/{mid}", body))
                result = "edited"
            except OSError as e:
                if "HTTP 404" not in str(e):
                    raise
                mid = None  # the message was deleted: post a new one
        if not mid:
            reply = json.loads(_bounded(lambda: notify.discord_call("POST", f"{url}?wait=true", body)) or b"{}")
            new = str(reply.get("id", "")) if isinstance(reply, dict) else ""
            if not new.isdigit():
                raise ValueError("no message id")
            mid, result = new, "posted"
    except Exception as e:  # noqa: BLE001  by type only: never the address
        _write(path, {**rec, "time": now})  # a failing server is not hammered either
        print(f"site-run: board: {type(e).__name__}", file=sys.stderr)
        return "failed"
    _write(path, {"message_id": mid, "hash": digest, "time": now})
    return result
