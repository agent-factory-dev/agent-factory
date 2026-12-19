"""An area's pinned plugin copy (item 27d): <area>/.factory/plugin/ and its lock <area>/.factory/plugin.lock. Loaded by
path; standard library only.

Sessions load the AREA's copy (--plugin-dir <area>/.factory/plugin), never the machine-wide install and never the dev
folder. `factory-install --area <area>` makes it from the machine-wide install (<home>/plugin/current, made by
`factory-install`, with its own lock <home>/plugin/<name>.lock) and writes plugin.lock: version, commit, tree. The tree
is tree_hash() of the copy: every path, its exec bit and the sha256 of its bytes. Before a session starts, verify()
hashes the copy again: a missing copy, a missing or unreadable lock, or another tree refuses (fail closed), naming the
next command. This module is the one reader and writer of plugin.lock.

The floors (core/ontology.yaml `floors:`) live in the plugin, so in the copy too: floors() gives the stricter of the
running code's floors and the area copy's (a copy can raise a floor, never lower one; neither can the site file).

Updating a copy is red: install() changes a pinned copy only when the owner types the new tree hash (--approve).
The new copy is built in a temp folder inside .factory, checked, then renamed into place; the old copy is moved into
.factory/archive/ (never deleted). Safe to rerun after a kill: a half-made temp folder is archived on the next run.
"""

import fcntl
import hashlib
import importlib.util
import os
import re
import secrets
import shlex
import shutil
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
PARTS = (".claude-plugin", "agents", "skills", "core")  # what an area's copy holds, and what every lock's tree hash covers

_ospec = importlib.util.spec_from_file_location("ontology_pc", Path(__file__).resolve().parent.parent / "core" / "ontology.py")
ontology = importlib.util.module_from_spec(_ospec)
_ospec.loader.exec_module(ontology)


class PluginCopyError(Exception):
    """The plugin copy cannot be used or made: one line with the next command. Callers refuse."""


def copy_dir(site_dir):
    return Path(site_dir) / COPY


def lock_path(site_dir):
    return Path(site_dir) / LOCK


def _area(site_dir):
    return shlex.quote(str(Path(site_dir).parent))


def tree_hash(folder, only=None):
    """With `only` (top-level names), only those entries are hashed and the rest of the folder (the install's bin/, lib/,
    bot/ and a bot .venv) is ignored. sha256 (hex) over every entry of `folder`: 'd <path>' for a folder, 'f <x|-> <path> <sha256>' for a file.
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
        if only is not None and Path(top) == folder:
            dirs[:] = [d for d in dirs if d in only]
            files = []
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
    """{'version', 'commit', 'tree', 'installed at'} from a lock file (plugin.lock, or the machine-wide <name>.lock).
    None if there is none. PluginCopyError if it is not exactly as write_lock() writes it."""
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
            raise PluginCopyError(f"{path}: the line {ln[:80]!r} is not as factory-install writes it")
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
    PluginCopyError naming the next command (fail closed)."""
    site_dir = Path(site_dir)
    cp, lk, area = copy_dir(site_dir), lock_path(site_dir), _area(site_dir)
    fix = f"run  factory-install --area {area}  (the owner; sessions load only the area's own copy)"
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


def label(lock):
    """'<version>-<short commit>' for run records."""
    c = lock["commit"]
    return f"{lock['version']}-{c[:7]}{'-dirty' if c.endswith('-dirty') else ''}"


# ---------------------------------------------------------------- floors


def floors(site_dir, core):
    """The floors in force for this area: the stricter of `core` (the running code's core/ontology.yaml, loaded) and the
    area copy's core/ontology.yaml, when the area has a copy. A copy whose ontology cannot be read raises
    PluginCopyError (fail closed). Returns a new floors dict; core['model_ranks'] orders checker models."""
    f = dict(core["floors"])
    p = copy_dir(site_dir) / "core" / "ontology.yaml"
    if not os.path.lexists(copy_dir(site_dir)):
        return f
    try:
        if p.is_symlink() or not p.is_file():
            raise ValueError("missing or not a plain file")
        theirs = ontology.parse(p.read_text(encoding="utf-8"), str(p)).get("floors")
        theirs = theirs if isinstance(theirs, dict) else {}  # no floors map: the keys below are missing (KeyError)
        ranks = core["model_ranks"]
        mn, mx = int(theirs["send_backs_min"]), int(theirs["send_backs_max"])
        model_min = theirs["checker_model_min"]
        if model_min not in ranks:
            raise ValueError(f"checker_model_min {model_min!r} is not in model_ranks")
    except (OSError, UnicodeDecodeError, ValueError, KeyError) as e:
        raise PluginCopyError(
            f"the area's plugin copy has no readable floors ({p}: {e}): run  factory-install --area {_area(site_dir)}"
        ) from None
    f["send_backs_min"] = max(f["send_backs_min"], mn)
    f["send_backs_max"] = min(f["send_backs_max"], mx)
    f["checker_model_min"] = max(f["checker_model_min"], model_min, key=ranks.index)
    nots = {x for x in (f["checker_model_not"], theirs.get("checker_model_not")) if x}
    f["checker_model_not"] = " ".join(sorted(nots))
    return f


def checker_model_problems(model, fl, ranks):
    """Why `model` may not be the checker under floors `fl` ([] = fine): it must name a model family of `ranks` (low to
    high), none of fl['checker_model_not'], and its lowest named family must be at least fl['checker_model_min']."""
    m = model.lower()
    banned = [x for x in fl["checker_model_not"].split() if x in m]
    if banned:
        return [f"settings: models.checker is {model!r}: the checker may not be {banned[0]}"]
    found = [r for r in ranks if r in m]
    if not found:
        return [f"settings: models.checker is {model!r}: not a model the floors can rank ({', '.join(ranks)})"]
    low = min(found, key=ranks.index)
    if ranks.index(low) < ranks.index(fl["checker_model_min"]):
        return [f"settings: models.checker is {model!r}: below the floor {fl['checker_model_min']}"]
    return []


# ---------------------------------------------------------------- install


def source(home):
    """(folder, lock) of the machine-wide install (<home>/plugin/current and <home>/plugin/<name>.lock), checked
    against its lock. PluginCopyError if it is missing, has no lock (installed before item 27d) or differs."""
    root = Path(home) / "plugin"
    cur = root / "current"
    if not (cur / ".claude-plugin" / "plugin.json").is_file():
        raise PluginCopyError("the factory is not installed: run  factory-install  first (it is the source of every area's copy)")
    real = cur.resolve()
    lock = read_lock(root / f"{real.name}.lock")
    if lock is None:
        raise PluginCopyError(f"the machine-wide install {real.name} has no lock (made before item 27d): run  factory-install  again")
    have = tree_hash(real, PARTS)
    if have != lock["tree"]:
        raise PluginCopyError(f"the machine-wide install {real} is not what its lock pins (changed by hand?): run  factory-install  again")
    return real, lock


def _hold(site_dir):
    d = Path(site_dir) / "locks"
    d.mkdir(parents=True, exist_ok=True)
    fh = os.fdopen(os.open(d / ".plugin-copy.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise PluginCopyError(
            "another factory-install --area is updating this area's plugin copy; run it again when it has finished"
        ) from None
    return fh


def _archive(site_dir, path, what):
    a = Path(site_dir) / "archive"
    a.mkdir(exist_ok=True)
    dest = a / f"{what}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(3)}"
    os.rename(path, dest)
    return dest


def install(site_dir, home, approve=None):
    """Make or update the area's copy from the machine-wide install. Returns (changed, lines to print). Updating a
    pinned copy to another tree needs approve == the new tree hash (red: the owner types it); without it nothing
    changes and PluginCopyError says what would change and what to type."""
    site_dir = Path(site_dir)
    fh = _hold(site_dir)  # before the first change
    try:
        for left in sorted(site_dir.glob(".plugin-new-*")):  # a killed run's half-made copy: archived, never deleted
            _archive(site_dir, left, "plugin-unfinished")
        src, slock = source(home)
        cp, lk = copy_dir(site_dir), lock_path(site_dir)
        try:
            old = read_lock(lk)
        except PluginCopyError:
            old = {"version": "unknown", "commit": "unknown", "tree": "an unreadable lock"}
        if old is None and os.path.lexists(cp):
            old = {"version": "unknown", "commit": "unknown", "tree": "no lock"}
        new = slock["tree"]
        try:
            same = old is not None and old["tree"] == new and tree_hash(cp) == new
        except PluginCopyError:
            same = False
        if same:
            return False, [f"the area's plugin copy is already {label(slock)} (tree {new[:12]}): nothing to do"]
        change = f"{old['version']} ({old['commit'][:12]}) -> {slock['version']} ({slock['commit'][:12]})" if old else ""
        if old is not None and old["tree"] != new and approve != new:
            raise PluginCopyError(
                f"updating the area's plugin copy is red (the owner approves it): {change}; new tree {new}.\n"
                f"  To update, type:  factory-install --area {_area(site_dir)} --approve {new}"
                + (f"\n  (--approve {approve} is not that tree: nothing changed)" if approve else "")
            )
        tmp = site_dir / f".plugin-new-{secrets.token_hex(4)}"
        shutil.copytree(src, tmp, symlinks=True, ignore=lambda d, names: [n for n in names if Path(d) == src and n not in PARTS])
        if tree_hash(tmp) != new:
            _archive(site_dir, tmp, "plugin-bad-copy")
            raise PluginCopyError(
                "the copy came out different from the machine-wide install (changed meanwhile?): nothing changed; run it again"
            )
        kept = _archive(site_dir, cp, "plugin") if os.path.lexists(cp) else None
        os.rename(tmp, cp)
        write_lock(lk, slock["version"], slock["commit"], new)
        lines = [f"installed the plugin {label(slock)} in {cp} (tree {new})", f"lock: {lk}"]
        if change:
            lines.insert(0, f"plugin: {change}")
        if kept:
            lines.append(f"the old copy is kept in {kept}")
        return True, lines
    finally:
        fh.close()
