"""Deny paths (item 24a): paths in the area no builder may change. Loaded by path; stdlib only.

The globs come from lib/recipe.py (the site file's "## Deny paths", checked by recipe.check_glob) plus the core's floor
(core/ontology.yaml deny_paths), which always applies: an area adds, never removes. Glob rules (docs/site-recipe.md):
a pattern is relative to the area's root and anchored there; '*' and '?' match within one name (never a '/'); '**' as a
whole name matches any number of folders (also none); a pattern that names a folder covers everything in it; names are
compared without regard to case (macOS folders are case-insensitive, so INFRA/x lands in infra/).

The check runs after building on the real change: `git diff --raw --no-renames` between the merge base of main and
refs/factory/<id>, read in the TRUSTED repo by the caller's git (never agent output). Every changed path counts, so a
rename into or out of a denied path counts (it is a delete plus an add). A changed symlink counts if where it points
(followed through other links on the branch) is denied, holds a denied path, or cannot be told (absolute, out of the
area, a loop, unreadable). Anything git or this module cannot read raises: the caller holds the item, never passes it.
"""

import fnmatch
import importlib.util
import posixpath
from pathlib import Path

_spec = importlib.util.spec_from_file_location("ontology", Path(__file__).resolve().parent.parent / "core" / "ontology.py")
ontology = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ontology)
LINK = "120000"
MAX_LINK_BYTES = 4096
MAX_HOPS = 40
MAX_SHOWN = 30


class DenyError(RuntimeError):
    """The change could not be read or judged: the caller holds the item (never a pass)."""


def effective(recipe):
    """The core floor, then the area's own globs (an area can only add)."""
    return list(dict.fromkeys([*ontology.load()["deny_paths"], *recipe.deny_paths]))


def _parts(p):
    return [x.lower() for x in p.strip("/").split("/") if x]


def _walk(pat, path, below_ok, above_ok):
    """Segment match. below_ok: the pattern may end before the path (a folder covers what is in it). above_ok: the
    path may end before the pattern (the path is a folder that could hold a match)."""
    if not pat:
        return below_ok or not path
    if not path:
        return above_ok or all(x == "**" for x in pat)
    if pat[0] == "**":
        return _walk(pat[1:], path, below_ok, above_ok) or _walk(pat, path[1:], below_ok, above_ok)
    return fnmatch.fnmatchcase(path[0], pat[0]) and _walk(pat[1:], path[1:], below_ok, above_ok)


def matches(pattern, path):
    """True if `path` (relative, '/'-separated) is denied by `pattern`: itself, or inside a denied folder."""
    return _walk(_parts(pattern), _parts(path), True, False)


def holds(pattern, folder):
    """True if `folder` is, or could hold, something `pattern` denies ('' = the area's root)."""
    return _walk(_parts(pattern), _parts(folder), True, True)


def _shown(path):
    """A path as fixed, printable text (git paths are bytes the builder chose: no newline or control gets through)."""
    return "".join(chr(b) if 0x20 <= b <= 0x7E else f"\\x{b:02x}" for b in path.encode("utf-8", "surrogateescape"))


def changes(git_out, base, ref):
    """[(path, new mode, new blob)] for every path the change touches (renames as delete + add). git_out(*args) -> bytes
    must raise on a git failure."""
    raw = git_out("diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--no-ext-diff", "--no-textconv", base, ref)
    fields = raw.split(b"\0")
    if fields and fields[-1] == b"":
        fields.pop()
    if len(fields) % 2:
        raise DenyError("cannot read the change's file list (git diff --raw)")
    out = []
    for meta, path in zip(fields[0::2], fields[1::2], strict=True):
        m = meta.decode("ascii", "replace").split()
        if len(m) != 5 or not m[0].startswith(":") or not path:
            raise DenyError("cannot read the change's file list (git diff --raw)")
        out.append((path.decode("utf-8", "surrogateescape"), m[1], m[3]))
    return out


def _entry(git_out, ref, path):
    """(mode, blob) of `path` on `ref`, or None if it is not there."""
    raw = git_out("--literal-pathspecs", "ls-tree", "-z", "--full-tree", ref, "--", path)
    entry = raw.rstrip(b"\0")
    if not entry:
        return None
    meta = entry.partition(b"\t")[0].decode("ascii", "replace").split()
    if len(meta) != 3:
        raise DenyError(f"cannot read {_shown(path)} on the branch")
    return meta[0], meta[2]


def _target(git_out, blob):
    size = git_out("cat-file", "-s", blob).strip()
    if not size.isdigit() or int(size) > MAX_LINK_BYTES:
        return None
    return git_out("cat-file", "blob", blob).decode("utf-8", "surrogateescape")


def link_points(git_out, ref, link, blob):
    """Where the link at `link` points, as a path from the area's root, following links on `ref`; None if it cannot be
    told (absolute, out of the area, too many hops, unreadable)."""
    target = _target(git_out, blob)
    hops = 0
    while True:
        if target is None or target.startswith("/") or not target:
            return None
        rel = posixpath.normpath(posixpath.join(posixpath.dirname(link), target))
        if rel == ".." or rel.startswith("../"):
            return None
        rel = "" if rel == "." else rel
        parts, done = rel.split("/") if rel else [], True
        for i in range(1, len(parts) + 1):  # a link part way along (docs/alias/x with docs/alias -> ../infra)
            e = _entry(git_out, ref, "/".join(parts[:i]))
            if e and e[0] == LINK:
                hops += 1
                if hops > MAX_HOPS:
                    return None
                link, target = "/".join(parts[:i]), _target(git_out, e[1])
                if target is not None and i < len(parts):
                    target = posixpath.join(target, *parts[i:])
                done = False
                break
        if done:
            return rel


def problems(git_out, base, ref, patterns):
    """[(path, why)] for every touched path the patterns deny. Raises DenyError (or the git error) if it cannot tell."""
    out = []
    for path, mode, blob in changes(git_out, base, ref):
        hit = next((p for p in patterns if matches(p, path)), None)
        if hit:
            out.append((path, f"matches {hit}"))
        elif mode == LINK:
            to = link_points(git_out, ref, path, blob)
            if to is None:
                out.append((path, "a link whose target cannot be told (absolute, outside the area, or a loop)"))
            elif hit := next((p for p in patterns if holds(p, to)), None):
                out.append((path, f"a link into {hit}"))
    return out


def send_back(git_out, base, ref, patterns):
    """The SEND BACK text (fixed words and git's paths, escaped) if the change touches a denied path, else ''."""
    bad = problems(git_out, base, ref, patterns)
    if not bad:
        return ""
    lines = [f"- {_shown(p)} ({why})" for p, why in bad[:MAX_SHOWN]]
    if len(bad) > MAX_SHOWN:
        lines.append(f"- and {len(bad) - MAX_SHOWN} more")
    return (
        "SEND BACK\n\nThe change touches paths no builder may change in this area (the site file's Deny paths and the "
        "factory's floor). Undo every change to them, and do not rename, move or link anything into or out of them:\n" + "\n".join(lines)
    )


def session_rules(work, patterns):
    """Edit/Write deny rules for the builder's session (a second layer; the diff check above is the one that counts):
    each pattern, and everything under it, inside the work clone (both the path as given and as resolved)."""
    rules = []
    for w in dict.fromkeys([str(Path(work)), str(Path(work).resolve())]):
        for p in patterns:
            for tool in ("Edit", "Write"):
                rules += [f"{tool}(/{w}/{p})", f"{tool}(/{w}/{p}/**)"]
    return rules
