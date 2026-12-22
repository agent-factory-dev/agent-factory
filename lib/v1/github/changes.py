"""What a PR's branch holds against its base: the paths it changes, and how far it is behind. A `Core` first, a repo as "owner/name"."""

from urllib.parse import quote

from lib.v1.github.hierarchy import paged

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
