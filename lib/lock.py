"""One process at a time on a thing: an OS file lock on <folder>/locks/<name>.lock. Standard library only. The loop holds one per org,
and control/status.py one for each Status write.

fcntl.flock, exclusive and non-blocking. The OS frees it when the holder exits or is killed, so a
crash never leaves a stale lock and nobody has to guess from which folders exist. Hold the returned
file object until the work (and its record) is finished; closing it releases the lock.
"""

import fcntl
import os
import re

ITEM_ID = re.compile(r"[A-Za-z0-9_.-]+")


def valid(item):
    """The one rule for a name: letters, digits, - _ . only, and a valid git ref component: not
    starting or ending with a dot, no "..", not ending in ".lock". Check before building any path or ref."""
    return bool(ITEM_ID.fullmatch(item)) and not (item.startswith(".") or item.endswith((".", ".lock")) or ".." in item)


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
