"""An area's pinned plugin copy: <area>/.factory/plugin/ and its lock <area>/.factory/plugin.lock. Standard library only.

A session loads the copy of its area (--plugin-dir <area>/.factory/plugin): the agents of the code that runs, never a folder that
is being worked on. delivery/session.py (pin_plugin) makes the copy and has write_lock() write plugin.lock beside it: version,
commit, tree. The tree is tree_hash() of the copy: every path, its exec bit and the sha256 of its bytes. Before a session starts,
verify() hashes the copy again: a missing copy, a missing or unreadable lock, or another tree refuses (fail closed). This module
is the one reader and writer of plugin.lock.
"""

import hashlib
import os
import re
import secrets
import stat
from datetime import UTC, datetime
from pathlib import Path

COPY = "plugin"
LOCK = "plugin.lock"
LOCK_KEYS = ("version", "commit", "tree", "installed at")
_VALUE = {
    "version": re.compile(r"[A-Za-z0-9._+-]{1,64}"),
    "commit": re.compile(r"[0-9a-f]{7,64}(-dirty)?"),
    "tree": re.compile(r"[0-9a-f]{64}"),
    "installed at": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"),
}
MAX_FILES = 5000


class PluginCopyError(Exception):
    """The plugin copy cannot be used or made, in one line. Callers refuse."""


def copy_dir(site_dir):
    return Path(site_dir) / COPY


def lock_path(site_dir):
    return Path(site_dir) / LOCK


def tree_hash(folder):
    """sha256 (hex) over every entry of `folder`: 'd <path>' for a folder, 'f <x|-> <path> <sha256>' for a file.
    Paths are relative, '/'-separated, sorted. A link, device, socket or fifo anywhere (or the folder itself a link)
    raises PluginCopyError: nothing is followed."""
    folder = Path(folder)
    try:
        st = os.lstat(folder)
    except OSError as e:
        raise PluginCopyError(f"{folder} cannot be read: {e}") from None
    if not stat.S_ISDIR(st.st_mode):
        raise PluginCopyError(f"{folder} is not a plain folder")
    lines, count = [], 0
    for top, dirs, files in os.walk(folder, onerror=_raise):
        dirs.sort()
        for name in sorted(dirs + files):
            p = Path(top) / name
            rel = p.relative_to(folder).as_posix()
            if any(ord(c) < 0x20 or c == "\x7f" for c in name):  # keeps one line per entry: no framing collisions
                raise PluginCopyError(f"{folder} holds a name with a control character")
            count += 1
            if count > MAX_FILES:
                raise PluginCopyError(f"{folder} holds over {MAX_FILES} entries")
            try:
                m = os.lstat(p).st_mode
            except OSError as e:
                raise PluginCopyError(f"{p} cannot be read: {e}") from None
            if stat.S_ISDIR(m):
                lines.append(f"d {rel}")
            elif stat.S_ISREG(m):
                h = hashlib.sha256()
                try:
                    with open(p, "rb") as f:
                        for chunk in iter(lambda: f.read(1 << 16), b""):
                            h.update(chunk)
                except OSError as e:
                    raise PluginCopyError(f"{p} cannot be read: {e}") from None
                lines.append(f"f {'x' if m & 0o111 else '-'} {rel} {h.hexdigest()}")
            else:
                raise PluginCopyError(f"{p} is a link or not a plain file (a plugin copy holds only plain files)")
    return hashlib.sha256("\n".join(lines).encode("utf-8", "surrogateescape")).hexdigest()


def _raise(e):
    raise PluginCopyError(f"cannot read {e.filename}: {e.strerror}")


def read_lock(path):
    """{'version', 'commit', 'tree', 'installed at'} from plugin.lock. None if there is none. PluginCopyError if it is not exactly as write_lock() writes it."""
    path = Path(path)
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file():
        raise PluginCopyError(f"{path} is not a plain file")
    try:
        text = path.read_bytes()[:4096].decode("ascii")
    except (OSError, UnicodeDecodeError) as e:
        raise PluginCopyError(f"{path} cannot be read: {e}") from None
    out = {}
    for ln in text.split("\n"):
        if not ln:
            continue
        key, sep, value = ln.partition(": ")
        if not sep or key not in LOCK_KEYS or key in out or not _VALUE[key].fullmatch(value):
            raise PluginCopyError(f"{path}: the line {ln[:80]!r} is not as the factory writes it")
        out[key] = value
    if set(out) != set(LOCK_KEYS):
        raise PluginCopyError(f"{path} lacks {', '.join(k for k in LOCK_KEYS if k not in out)}")
    return out


def write_lock(path, version, commit, tree):
    """Write a lock atomically (a temp file in the same folder, then rename). Values are checked first."""
    d = {"version": version, "commit": commit, "tree": tree, "installed at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
    for k, v in d.items():
        if not _VALUE[k].fullmatch(v):
            raise PluginCopyError(f"{k} {v!r} is not a plain value")
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    with open(tmp, "x", encoding="ascii") as f:
        f.write("".join(f"{k}: {d[k]}\n" for k in LOCK_KEYS))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return d


def verify(site_dir):
    """(the copy's folder, its lock) if the area's copy is there and is exactly what plugin.lock pins; else
    PluginCopyError (fail closed)."""
    site_dir = Path(site_dir)
    cp, lk = copy_dir(site_dir), lock_path(site_dir)
    fix = "the next session makes it again"
    if not os.path.lexists(cp):
        raise PluginCopyError(f"the area has no plugin copy ({cp} is missing): {fix}")
    lock = read_lock(lk)
    if lock is None:
        raise PluginCopyError(f"the area's plugin copy has no lock ({lk} is missing): {fix}")
    have = tree_hash(cp)
    if have != lock["tree"]:
        raise PluginCopyError(
            f"the area's plugin copy is not what {lk} pins (tree {have[:12]}, pinned {lock['tree'][:12]}: changed by hand, or "
            f"an update did not finish): {fix}"
        )
    return cp, lock
