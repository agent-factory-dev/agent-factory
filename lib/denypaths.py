"""Deny paths: which of the paths a change touches match a list of patterns. Standard library only. The callers in
delivery/stages/ give the list to problems(); a build's list is DENIED in build.py.

A pattern is relative to the repository's root and anchored there; '*' and '?' match within one name (never a '/'); '**' as a
whole name matches any number of folders (also none); a pattern that names a folder covers everything in it; names are
compared after Unicode NFKC and case folding (macOS folders fold case and Unicode forms, so INFRA/x, a long-s
\u017fecrets/x and an NFD-accented name land where their plain form does; folding wider than the disk only denies more).

The check runs after a build, on the real change: `git diff --raw --no-renames` between the merge base with
the default branch and the branch's tip, read in the factory's own bare repo (never what the session says). Every changed path
counts, so a rename into or out of a denied path counts (it is a delete plus an add). A changed symlink counts if where it points
(followed through other links on the branch) is denied, holds a denied path on the branch, or cannot be told (absolute, out of the
repository, a loop, unreadable, or any step of the way not an exact existing entry on the branch: a name in another case
counts). Submodules are never hidden (--ignore-submodules=none overrides a .gitmodules `ignore = all`). Anything git or this
module cannot read raises: the caller refuses the change, never passes it.
"""

import fnmatch
import unicodedata

LINK = "120000"
MAX_LINK_BYTES = 4096
MAX_HOPS = 40
DIFF = ("--no-ext-diff", "--no-textconv", "--ignore-submodules=none")  # a .gitmodules `ignore = all` never hides a change


class DenyError(RuntimeError):
    """The change could not be read or judged: the caller refuses it (never a pass)."""


def _parts(p):
    return [unicodedata.normalize("NFKC", x).casefold() for x in p.strip("/").split("/") if x]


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


def _under(git_out, ref, to):
    """`to` and every path on `ref` under it ('' = the root): what a link to it reaches."""
    raw = git_out("--literal-pathspecs", "ls-tree", "-r", "-z", "--name-only", "--full-tree", ref, *(["--", to] if to else []))
    return [to, *(x.decode("utf-8", "surrogateescape") for x in raw.split(b"\0") if x)]


def _shown(path):
    """A path as fixed, printable text (git paths are bytes the builder chose: no newline or control gets through)."""
    return "".join(chr(b) if 0x20 <= b <= 0x7E else f"\\x{b:02x}" for b in path.encode("utf-8", "surrogateescape"))


def changes(git_out, base, ref):
    """[(path, new mode, new blob)] for every path the change touches (renames as delete + add). git_out(*args) -> bytes
    must raise on a git failure."""
    raw = git_out("diff", "--raw", "-z", "--no-renames", "--no-abbrev", *DIFF, base, ref)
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
    """(mode, blob) of `path` on `ref` if an entry of exactly that name is there (case and bytes), else None."""
    want = path.encode("utf-8", "surrogateescape")
    for entry in git_out("--literal-pathspecs", "ls-tree", "-z", "--full-tree", ref, "--", path).split(b"\0"):
        meta, tab, name = entry.partition(b"\t")
        meta = meta.decode("ascii", "replace").split()
        if entry and (len(meta) != 3 or not tab):
            raise DenyError(f"cannot read {_shown(path)} on the branch")
        if entry and name == want:
            return meta[0], meta[2]
    return None


def _target(git_out, blob):
    size = git_out("cat-file", "-s", blob).strip()
    if not size.isdigit() or int(size) > MAX_LINK_BYTES:
        return None
    return git_out("cat-file", "blob", blob).decode("utf-8", "surrogateescape")


def link_points(git_out, ref, link, blob):
    """Where the link at `link` points, as a path from the root, resolved one name at a time as the disk would
    (a '..' after a link leaves where the link went, not where it is written), following links on `ref`. None if it
    cannot be told (absolute, out of the repository, too many hops, unreadable, or a step that is not an exact existing entry
    on `ref`: fail closed, so a name in another case, which the disk would follow, is never judged by its spelling)."""
    done, todo, hops = link.split("/")[:-1], [_target(git_out, blob)], 0
    while todo:
        name = todo.pop(0)
        if name is None or name.startswith("/") or not name:
            return None
        if "/" in name:
            todo[:0] = [x for x in name.split("/") if x] or [None]
            continue
        if name == ".":
            continue
        if name == "..":
            if not done:
                return None
            done.pop()
            continue
        e = _entry(git_out, ref, "/".join([*done, name]))
        if e is None:
            return None
        if e[0] != LINK:
            done.append(name)
            continue
        hops += 1
        if hops > MAX_HOPS:
            return None
        todo.insert(0, _target(git_out, e[1]))
    return "/".join(done)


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
                out.append((path, "a link whose target cannot be told (absolute, outside the area, missing, a loop, or another case)"))
            elif hit := next((p for x in _under(git_out, ref, to) for p in patterns if matches(p, x)), None):  # one ls-tree per link
                out.append((path, f"a link into {hit}"))
    return out
