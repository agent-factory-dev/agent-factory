"""One run (or drop) of an item at a time: an OS file lock on <site>/locks/<item>.lock. Loaded by path.

fcntl.flock, exclusive and non-blocking. The OS frees it when the holder exits or is killed, so a
crash never leaves a stale lock and nobody has to guess from which folders exist. Hold the returned
file object until the work (and its record) is finished; closing it releases the lock.
"""

import fcntl
import os
import re
from datetime import UTC, datetime
from pathlib import Path


class Locked(Exception):
    pass


def acquire(site_dir, item):
    """The open lock file (keep it open), or raises Locked if another process holds it."""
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


def dropped(site_dir, item, path=None):
    """True if a person dropped the item and it has not been put back. Decided from the drop's own sidecar
    (<site>/archive/dropped/<item>-<time>/dropped.json, state `dropping` or `dropped`) alone: a run
    record never undoes a drop. Only a person re-adding the item file to inbox/ does: `path` is that file,
    and it must be newer than the drop; the factory then writes a `readded` marker beside the sidecar.
    Anything unreadable counts as dropped (fails closed)."""
    base = site_dir / "archive" / "dropped"
    pat = re.compile(re.escape(item) + r"-(\d{8}T\d{12}Z)")
    try:
        drops = sorted(
            (m.group(1), d) for d in base.iterdir() if (m := pat.fullmatch(d.name)) and (d / "dropped.json").is_file()
        ) if base.is_dir() else []  # fmt: skip
        if not drops:
            return False
        stamp, d = drops[-1]
        if (d / "readded").exists():
            return False
        when = datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC).timestamp()
        if (
            path
            and Path(path).is_file()
            and Path(path).resolve().parent == (site_dir / "inbox").resolve()
            and Path(path).stat().st_mtime > when
        ):
            (d / "readded").write_text("a person put the item back in inbox/\n", encoding="utf-8")
            return False
    except (OSError, ValueError):
        pass
    return True


def guard(site_dir, item, path, die):
    """What site-run does before it touches an item: take its lock, refuse a dropped item. Returns the
    lock (keep it until the run record is written). `die(message)` ends the program."""
    try:
        fh = acquire(site_dir, item)
    except Locked as e:
        die(str(e))
    if dropped(site_dir, item, path):
        die(f"{item} was dropped by a person; to run it again, put a new item file in inbox/ (a person's step)")
    return fh
