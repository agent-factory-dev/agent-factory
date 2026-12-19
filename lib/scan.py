"""The public-repo scan (finish step push-pr): what an item would make public, checked before anything is pushed.
Loaded by path; stdlib only.

findings() reads exactly what a push of the item's commit would send, from the trusted repo (git, never a working
tree): every commit of `tip --not <what origin already has>` (git rev-list), one by one, each part read by its own git call
(metadata split on NUL, names from -z lists, so no byte in a message or a file can hide what follows) (a secret added and removed again in the
branch still counts): each added line of its patch (as text, no textconv or external diff; a merge against its first
parent), each file name it touches (an empty new file too), its message, author and committer; and any extra text
(the PR title and body). It looks for absolute home paths (a name under /Users or
/home, the owner's own home as ~ expands), secret-shaped strings (tokens, keys, webhook URLs, private key
blocks, a password in a URL) and the area's own `scan_deny:` words (factory.md front matter, whole words, any
case). A finding is "<kind>: <where>:<line>"; the matched text is never printed or stored (it may be the secret).
"""

import re
from pathlib import Path

CAP = 200  # findings listed at most (the count is still exact)
HOME_PATH = re.compile(r"(?<![A-Za-z0-9_.~-])/(?:Users|home)/(?!Shared(?![A-Za-z0-9._-]))[A-Za-z0-9._-]+")
SECRETS = (
    ("private key", r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY"),
    ("anthropic key", r"\bsk-ant-[A-Za-z0-9_-]{10,}"),
    ("api key", r"\bsk-(?!ant-)[A-Za-z0-9_-]{20,}"),
    ("github token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("aws key id", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("google api key", r"\bAIza[0-9A-Za-z_-]{35}"),
    ("stripe key", r"\b[rs]k_live_[0-9A-Za-z]{16,}"),
    ("webhook url", r"discord(?:app)?\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]{20,}"),
    ("webhook url", r"hooks\.slack\.com/services/[A-Za-z0-9/_-]{20,}|ntfy\.sh/af-[A-Za-z0-9_-]{8,}"),
    ("password in a url", r"\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]{3,}@"),
    (
        "secret assignment",
        r"(?i)\b[a-z0-9_]*(?:api[_-]?key|secret|token|passw(?:or)?d)[a-z0-9_]*[\"']?\s*[:=]\s*[\"'][A-Za-z0-9+/_.=-]{16,}[\"']",
    ),
)
SECRET_RES = tuple((k, re.compile(p)) for k, p in SECRETS)
HUNK = re.compile(r"^@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,[0-9]+)? @@")


class ScanError(Exception):
    """The change could not be read: the scan cannot say it is clean (the item is held, nothing pushed)."""


def deny_patterns(words):
    """One compiled pattern per scan_deny word: the word whole (not inside a longer word), any case."""
    return [re.compile(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", re.IGNORECASE) for w in words]


def line_kinds(line, deny, home):
    """The kinds of finding on one line (each kind once)."""
    out = []
    if HOME_PATH.search(line) or (home and home in line):
        out.append("home path")
    out += [f"secret ({k})" for k, rx in SECRET_RES if rx.search(line)]
    out += [f"scan_deny word #{n}" for n, rx in enumerate(deny, 1) if rx.search(line)]
    return out


def scan_text(where, text, deny, home, out):
    for n, line in enumerate(text.splitlines(), 1):
        out += [f"{k}: {where}:{n}" for k in line_kinds(line, deny, home)]


def scan_patch(diff, names, where, deny, home, out, seen):
    """One commit's -U0 patch: each added line with its line number in the new file. `names`: the commit's paths from
    `diff-tree -z --name-only` (never quoted), in the patch's order: the n-th `diff --git` header is the n-th name. Each
    name is scanned once per scan. A patch whose headers do not match the names raises ScanError (never clean)."""
    for p in names:
        if p not in seen:
            seen.add(p)
            out += [f"{k}: {p} (file name)" for k in line_kinds(p, deny, home)]
    k, path, n, hunk = -1, "", 0, False
    for raw in diff.split("\n"):
        if raw.startswith("diff --git "):  # added and removed lines start with + or -: content never reads as a header
            k, hunk = k + 1, False
            if k >= len(names):
                raise ScanError(f"{where}: more files in the patch than in its name list")
            path = names[k]
            continue
        m = HUNK.match(raw)
        if m:
            n, hunk = int(m.group(1)), True
        elif hunk and raw.startswith("+"):
            out += [f"{kind}: {path}:{n} ({where})" for kind in line_kinds(raw[1:], deny, home)]
            n += 1
    if k + 1 != len(names):
        raise ScanError(f"{where}: {len(names)} file(s) changed but {k + 1} in the patch")


def owner_home(home):
    """The owner's home as ~ expands, when it is a real path worth looking for (not / or empty)."""
    h = str(home or "").rstrip("/")
    return h if len(h) > 1 else ""


def findings(git, tip, exclude=(), deny_words=(), home=None, extra=()):
    """List of findings ([] = clean) for the commits of `tip --not exclude` (exclude: commits origin already has).
    git(*args, input=None) -> stdout bytes of git in the trusted repo (raises on failure). extra: (where, text) pairs,
    such as ("PR title", title). Raises ScanError if the commits cannot be read."""
    deny, home, out, seen = deny_patterns(deny_words), owner_home(home if home is not None else Path.home()), [], set()
    revs = "".join([f"{tip}\n", *(f"^{x}\n" for x in exclude)]).encode()
    diff = ("-a", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/")
    try:  # one commit at a time, each part read on its own: nothing in a message or a file can shift the parser
        for line in git("rev-list", "--parents", "--stdin", input=revs).decode("ascii").splitlines():
            sha, *parents = line.split()
            if not all(re.fullmatch(r"[0-9a-f]{40,64}", x) for x in (sha, *parents)):
                raise ScanError(f"odd commit name in {line[:90]!r}")
            c = f"commit {sha[:10]}"
            meta = git("show", "-s", "--no-color", "--format=%an <%ae>%x00%cn <%ce>%x00%B", sha).decode("utf-8", "replace")
            author, committer, msg = meta.split("\x00", 2)  # names and emails never hold NUL; the message is last
            scan_text(f"{c} author", author, deny, home, out)
            scan_text(f"{c} committer", committer, deny, home, out)
            scan_text(f"{c} message", msg.strip("\n"), deny, home, out)
            pair = [parents[0], sha] if parents else ["--root", sha]  # a merge: against its first parent
            raw = git("diff-tree", "-r", "-z", "--name-only", "--no-commit-id", "--no-renames", *pair)
            names = [x.decode("utf-8", "replace") for x in raw.split(b"\x00") if x]
            patch = git("diff-tree", "-r", "-p", "--no-commit-id", *diff, *pair).decode("utf-8", "replace")
            scan_patch(patch, names, c, deny, home, out, seen)
    except ScanError:
        raise
    except Exception as e:  # noqa: BLE001  any failure to read or parse: never clean
        raise ScanError(f"cannot read the commits to push: {e}") from None
    for where, text in extra:
        scan_text(where, text, deny, home, out)
    return out
