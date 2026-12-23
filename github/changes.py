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


def change(core, repo, base, head):
    """What the commit `head` adds to the branch `base`, in a form that a rebase leaves as it is: each of its commits as its
    author wrote it, and its diff without line numbers and, except for a binary file, without blob ids."""
    url = f"/repos/{repo}/compare/{quote(base, safe='')}...{head}"
    got = core.rest("GET", url)
    commits = [(x["commit"]["message"], x["commit"]["author"]) for x in got["commits"]]
    diff = re.sub(r"(?m)^@@ .*$", "@@", core.rest("GET", url, accept=DIFF))
    files = re.split(r"(?m)^(?=diff --git )", diff)
    files = [f if "\nBinary files " in f else re.sub(r"(?m)^index \w+\.\.\w+", "index", f) for f in files]
    return got["total_commits"], commits, files
