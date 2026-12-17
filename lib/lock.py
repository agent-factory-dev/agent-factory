"""One run (or drop) of an item at a time: an OS file lock on <site>/locks/<item>.lock. Loaded by path.

fcntl.flock, exclusive and non-blocking. The OS frees it when the holder exits or is killed, so a
crash never leaves a stale lock and nobody has to guess from which folders exist. Hold the returned
file object until the work (and its record) is finished; closing it releases the lock.
"""

import fcntl
import json
import os
import re
from pathlib import Path

ITEM_ID = re.compile(r"[A-Za-z0-9_.-]+")


def valid(item):
    """The one item-id rule: letters, digits, - _ . only, not starting with a dot. Check before building any path."""
    return bool(ITEM_ID.fullmatch(item)) and not item.startswith(".")


class Locked(Exception):
    pass


def acquire(site_dir, item):
    """The open lock file (keep it open), or raises Locked if another process holds it."""
    if not valid(item):
        raise ValueError(f"{item!r} is not a plain item name")
    d = site_dir / "locks"
    d.mkdir(exist_ok=True)
    fd = os.open(d / f"{item}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    fh = os.fdopen(fd, "r+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise Locked(f"{item} is being run or dropped right now (locks/{item}.lock is held); try again when it has finished") from None
    return fh


def drop_file(site_dir, item):
    """The drop's own sidecar, written only by the factory: <site>/drops/<item>.drop.json."""
    return site_dir / "drops" / f"{item}.drop.json"


def drop_state(site_dir, item):
    """The sidecar's dict, or None if the item was never dropped. Raises if it cannot be read (callers fail closed)."""
    f = drop_file(site_dir, item)
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None


def save_drop(site_dir, item, state):
    """Write the whole sidecar to a temp name, then rename it over the old one: a reader sees the old or the new."""
    f = drop_file(site_dir, item)
    f.parent.mkdir(exist_ok=True)
    tmp = f.with_name(f".{f.name}.tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def guard(site_dir, item, path, die):
    """What site-run does before it touches an item: take its lock and read the drop sidecar. Returns
    (lock, readded): keep the lock until the run record is written. `die(message)` ends the program.
    State `dropping`: refused, with the command to finish it. State `dropped`: only a file in inbox/ puts
    it back (the drop moved the item out and no agent writes inbox/, so it came from a person); the
    sidecar then says `readded`. Anything unreadable is refused."""
    if not valid(item):
        die(f"{item!r} is not a plain item name (letters, digits, - _ . only, not starting with a dot)")
    try:
        fh = acquire(site_dir, item)
    except Locked as e:
        die(str(e))
    try:
        state = drop_state(site_dir, item)
        st = state and state.get("state")
        if st == "dropping":
            die(f"{item} has a drop that did not finish; finish it first: site-drop {site_dir.name} {item}")
        if st is None or st == "readded":
            return fh, False
        if st != "dropped":
            die(f"{item}: the drop sidecar says {st!r}; refusing")
        if path is not None and Path(path).is_file() and Path(path).resolve().parent == (site_dir / "inbox").resolve():
            save_drop(site_dir, item, {**state, "state": "readded"})
            return fh, True
    except (OSError, ValueError, AttributeError) as e:
        die(f"{item}: the drop sidecar cannot be read ({e}); refusing")
    die(f"{item} was dropped by a person; to run it again, put its item file in inbox/ (a person's step)")
