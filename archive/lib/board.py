"""The Discord board (item 23d): one view-only message per area, edited in place. Loaded by path; stdlib only.

The area's own webhook (the hook of its own config, kind discord) posts the board once into its channel; the message id
is kept in <area>/.factory/board.json (mode 600; no address in it) and every refresh edits that message (PATCH).
A message that was deleted (404) is posted again. Lanes: Queued, Building, Checking, Held (reason and next
command), Done (last DONE_N). What it shows comes from ONE reader, lib/review_queue.py site_state(): item ids and
fixed words only (never a title or agent text). Nothing is read back from Discord except the id of a message
it just posted. A refresh is rate-limited (MIN_SECONDS per area, with or without a stored id; an unchanged board is
not sent) and never raises: a failure is reported by error type only, the address never. A refresh skipped by the
limit (or because another one holds <area>/.factory/board.lock) leaves <area>/.factory/board.dirty; the end of a run
refreshes with final=True, which waits out the rest of the window (at most MIN_SECONDS) so the board matches the final
state. A POST that timed out may still have reached Discord: the next refresh can then post a second message.
"""

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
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
    iw = notify.word(state.get("words") or {}, "item")
    then = lambda core: f" (then {', '.join(state.get('stages', {}).get(core, []))})" if state.get("stages", {}).get(core) else ""
    lines = [
        f"Board: {name(label)}" + (f" ({iw} ids)" if iw != "item" else ""),
        f"Queued: {ids(lanes['queued'])}",
        f"Building{then('building')}: {ids(lanes['building'])}",
        f"Checking{then('checking-work')}: {ids(lanes['checking'])}",
        "Held: " + ("-" if not held else ""),
        *[f"  {h}" for h in held[:PER_LANE]],
        *([f"  +{len(held) - PER_LANE} more"] if len(held) > PER_LANE else []),
        f"Done: {ids(lanes['done'][:DONE_N])}",
        f"Proposals: {state.get('proposals_open', '?')} open (site-proposals)",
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
    """Atomic: a private temp file in the same folder (mkstemp, mode 600), then rename over the target."""
    fd, tmp = tempfile.mkstemp(prefix=".board.", suffix=".tmp", dir=Path(path).parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dirty(site_dir, on):
    mark = Path(site_dir) / "board.dirty"
    try:
        if on:
            os.close(os.open(mark, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        else:
            mark.unlink(missing_ok=True)
    except OSError:
        pass


def is_dirty(site_dir):
    return (Path(site_dir) / "board.dirty").exists()


def refresh(site_dir, url=None, now=None, min_seconds=MIN_SECONDS, final=False):
    """Post or edit the area's board. Returns "posted", "edited", "same", "limited", "failed", or "off" (no Discord
    hook). `url` overrides the configured address (tests, against a server on 127.0.0.1). final: at the end of a run,
    wait out the rest of the rate window (at most min_seconds) instead of skipping."""
    site_dir = Path(site_dir)
    if url is None:
        try:
            cfg = notify.load(notify.config_path(site_dir))
        except notify.ConfigError:
            return "off"
        if cfg["kind"] != "discord":
            return "off"
        url = cfg["url"]
    lock = os.open(site_dir / "board.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            _dirty(site_dir, True)  # another refresh is running: it, or the end of the run, shows this change
            return "limited"
        return _refresh_locked(site_dir, url, now, min_seconds, final)
    finally:
        os.close(lock)  # releases the lock


def _refresh_locked(site_dir, url, now, min_seconds, final):
    path = site_dir / "board.json"
    rec = _read(path)
    label = area.label(site_dir.parent)
    _dirty(site_dir, False)  # a change made from here on re-marks it; one made before is in the text rendered next
    text = render(label, review_queue.site_state(label, site_dir))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    mid = rec.get("message_id") if isinstance(rec.get("message_id"), str) and rec["message_id"].isdigit() else None
    if mid and rec.get("hash") == digest:
        return "same"
    now = time.time() if now is None else now
    wait = min_seconds - (now - float(rec.get("time") or 0))
    if wait > 0:
        if not (final and mid and not rec.get("failed")):
            _dirty(site_dir, True)
            return "limited"
        time.sleep(min(wait, min_seconds))  # the end of a run: the last change is shown, not left stale
        now = time.time()
        _dirty(site_dir, False)
        text = render(label, review_queue.site_state(label, site_dir))
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if rec.get("hash") == digest:
            return "same"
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
        _dirty(site_dir, True)
        with contextlib.suppress(Exception):
            _write(path, {**rec, "time": now, "failed": True})  # a failing server is not hammered either
        print(f"site-run: board: {type(e).__name__}", file=sys.stderr)
        return "failed"
    try:
        _write(path, {"message_id": mid, "hash": digest, "time": now})
    except Exception as e:  # noqa: BLE001  the message went out; only its id was not kept
        print(f"site-run: board: {type(e).__name__}", file=sys.stderr)
    return result
