"""What a PR's branch holds against its base: the paths it changes, how far it is behind, and what a commit of it adds.
A `Core` first, a repo as "owner/name"."""

import re
from urllib.parse import quote

from github.hierarchy import paged
from github.pulls import DIFF

MAX_FILES = 3000  # GitHub lists no more files of a PR than this  # lint: ok


def files(core, repo, number):
    """Every path the PR touches, a renamed file under both names. None when GitHub does not list them all."""
    rows = paged(core, f"/repos/{repo}/pulls/{number}/files")
    if len(rows) >= MAX_FILES:
        return None
    return [p for r in rows for p in (r["filename"], r.get("previous_filename")) if p]


def behind(core, repo, base, head):
    """How many commits `base` (a branch) has that `head` (a commit sha) does not."""
    return core.rest("GET", f"/repos/{repo}/compare/{quote(base, safe='')}...{head}?per_page=1")["behind_by"]


INDEX = re.compile(r"(?m)^index (\w+)\.\.\w+")  # the line of a file's diff with its blob ids: on the base, and after the change
HUNK = re.compile(r"(?m)^@@ -[\d,]+ \+[\d,]+ @@")


def same_change(core, repo, base, old, new):
    """Does the commit `new` add to the branch `base` what `old` added, as after a rebase of `old`? The same commits as their
    authors wrote them (but for `old`'s merge commits, which a rebase drops) and, file by file, the same diff."""
    (commits, files), (new_commits, new_files) = (_added(core, repo, base, sha) for sha in (old, new))
    written = [(message, author) for message, author, parents in commits if parents < 2]
    return (
        written == [(message, author) for message, author, _ in new_commits]
        and len(files) == len(new_files)
        and all(map(_same_file, files, new_files))
    )


def _added(core, repo, base, head):
    """([(message, author, number of parents)] of the commits `head` has and `base` does not, the diff of each file)."""
    url = f"/repos/{repo}/compare/{quote(base, safe='')}...{head}"
    got = core.rest("GET", url)
    commits = [(x["commit"]["message"], x["commit"]["author"], len(x["parents"])) for x in got["commits"]]
    if got["total_commits"] != len(commits):  # GitHub cut the list short: equal to no other
        commits.append((head, None, 1))
    return commits, re.split(r"(?m)^(?=diff --git )", core.rest("GET", url, accept=DIFF))


def _same_file(old, new):
    """A file the base did not change comes out of a rebase byte for byte, blob ids and line numbers too. One the base did change
    may differ in those, and in nothing else. A binary file, or text that is not UTF-8, has only its blob ids to tell it apart."""
    was, now = INDEX.search(old), INDEX.search(new)
    if not (was and now) or was[1] == now[1] or "\nBinary files " in old or "\ufffd" in old + new:
        return old == new
    return HUNK.sub("@@", INDEX.sub("index", old)) == HUNK.sub("@@", INDEX.sub("index", new))
