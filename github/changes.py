"""What a PR's branch holds against its base: the paths a commit changes, how far it is behind, and what a commit of it adds.
A `Core` first, a repo as "owner/name"."""

import base64
import hashlib
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

MAX_FILES = 3000  # a change of this many paths is a person's: GitHub's own list of a PR's files stops here  # lint: ok


def files(core, repo, base, head):
    """{path: the mode `head` has it with, or None when it removes it} of every path the commit `head` changes since it left `base`
    (a branch); a renamed file is under both names. Read from the trees of the two commits: GitHub's list of a PR's files is of what
    its branch holds when asked, which is another commit while one is pushed and taken back. None when GitHub does not list every
    file, or MAX_FILES or more changed."""
    fork = core.rest("GET", f"/repos/{repo}/compare/{quote(base, safe='')}...{head}?per_page=1")["merge_base_commit"]["sha"]
    was, now = (_tree(core, repo, sha) for sha in (fork, head))
    if was is None or now is None:
        return None
    changed = sorted(p for p in was.keys() | now.keys() if was.get(p) != now.get(p))
    return None if len(changed) >= MAX_FILES else {p: now[p][0] if p in now else None for p in changed}


def behind(core, repo, base, head):
    """How many commits `base` (a branch) has that `head` (a commit sha) does not."""
    return core.rest("GET", f"/repos/{repo}/compare/{quote(base, safe='')}...{head}?per_page=1")["behind_by"]


def parent(core, repo, commit):
    """The first parent of `commit`: for the commit a pull request's merge made, the base as it was just before."""
    return core.rest("GET", f"/repos/{repo}/git/commits/{commit}")["parents"][0]["sha"]


def same_change(core, repo, base, old, new, merges=False):
    """Is the commit `new` nothing but `old` on a newer `base` (a branch or a commit), as after a rebase? The same commits as their authors
    wrote them (but for `old`'s merge commits, which a rebase drops), and every file exactly as git's three-way merge of `old`'s
    change onto the newer base makes it. `merges`: `new`'s merge commits are left out too, as when the base was merged into the
    branch; every file still has to match."""
    (fork, commits), (new_fork, new_commits) = (_added(core, repo, base, sha) for sha in (old, new))
    if [c[:2] for c in commits if c[2] < 2] != [c[:2] for c in new_commits if not (merges and c[2] > 1)]:
        return False
    trees = [_tree(core, repo, sha) for sha in (fork, old, new_fork, new)]
    if None in trees:
        return False
    return all(_follows(core, repo, *(t.get(path) for t in trees)) for path in set().union(*trees))


def _added(core, repo, base, head):
    """(where `head` left `base`, [(message, author, number of parents)] of the commits it has and `base` does not)."""
    got = core.rest("GET", f"/repos/{repo}/compare/{quote(base, safe='')}...{head}")
    commits = [(x["commit"]["message"], x["commit"]["author"], len(x["parents"])) for x in got["commits"]]
    if got["total_commits"] != len(commits):  # GitHub cut the list short: equal to no other
        commits.append((head, None, 1))
    return got["merge_base_commit"]["sha"], commits


def _tree(core, repo, commit):
    """{path: (mode, blob id)} of every file in `commit`. None when GitHub does not list them all."""
    got = core.rest("GET", f"/repos/{repo}/git/trees/{commit}?recursive=1")
    return None if got["truncated"] else {e["path"]: (e["mode"], e["sha"]) for e in got["tree"] if e["type"] != "tree"}


def _follows(core, repo, was, judged, base, head):
    """Is `head` what one file becomes when the change from `was` to `judged` is put on `base`? Each is (mode, blob id), or None
    for no file."""
    if base in (was, judged):  # the base left it alone, or made the very same change
        return head == judged
    if judged == was:  # the change left it alone
        return head == base
    if not (was and judged and base and head):  # one side added or removed what the other changed
        return False
    merged = _merge(*(_blob(core, repo, sha) for _, sha in (base, was, judged)))
    mode = base[0] if judged[0] == was[0] else judged[0]
    return merged is not None and head == (mode, hashlib.sha1(b"blob %d\0%s" % (len(merged), merged)).hexdigest())


def _blob(core, repo, sha):
    return base64.b64decode(core.rest("GET", f"/repos/{repo}/git/blobs/{sha}")["content"])


def _merge(base, was, judged):
    """git's three-way merge of one file's bytes. None when the two changes collide, or the file is not text."""
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder, name) for name in ("base", "was", "judged")]
        for path, data in zip(paths, (base, was, judged), strict=True):
            path.write_bytes(data)
        got = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True, check=False)
    return got.stdout if got.returncode == 0 else None
