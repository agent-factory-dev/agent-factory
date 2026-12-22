"""What the build stage does differently for a Research ticket. Not a stage itself (the name starts with `_`).

Its session is a researcher (agents/v1/researcher.md), which may read the web; its PR holds one ticket's findings in FOLDER and nothing else; its
follow-ups are filed with a Source of their own. The checker, CI and the merge treat it like any other ticket."""

import re

from lib import denypaths
from lib.v1.control.contracts import JOB
from lib.v1.github import hierarchy

ROLE = "researcher"
FOLDER = "docs/research"
PLAIN = ("100644", "000000")  # git's modes of an ordinary file and of a deleted one: no link, no program


def is_research(ctx, issue):
    return (issue["type"] or {}).get("name") == ctx.onto.jobtypes[JOB.RESEARCH]["github-type"]


def findings_file(number):
    return f"{FOLDER}/{number}-<short-name>.md"


def task(ctx, item):
    """The prompt lines only a researcher gets. A session that continues a ticket is told which follow-ups an earlier one gave."""
    text = [f"Write the findings to one file, {findings_file(ctx.issue(item)[1])}. A change to any other file is refused."]
    filed = [i["title"] for i in hierarchy.sub_issues(ctx.core, *ctx.issue(item))]
    if filed:
        text += ["", "These follow-ups are filed already, leave them out of yours:", *(f"- {title}" for title in filed)]
    return text


def new_ideas(ctx, item, session, ideas):
    """The follow-ups without those an earlier session of this ticket gave. What this session's own drop file has filed so far does not
    count (its name is in the mark lib/v1/ideas/filing.py leaves): a second try must write the same file, whose places the marks name."""
    if not ideas:
        return []
    others = [i for i in hierarchy.sub_issues(ctx.core, *ctx.issue(item)) if session not in (i["body"] or "")]
    filed = {i["title"].strip().casefold() for i in others}
    return [idea for idea in ideas if idea["title"].strip().casefold() not in filed]


def problems(read, base, tip, number):
    """[(path, why)] of what the change touches besides this ticket's findings, in the form of denypaths.problems."""
    own = re.compile(rf"{FOLDER}/{number}-[^/]+\.md")
    found = []
    for path, mode, _ in denypaths.changes(read, base, tip):
        if not own.fullmatch(path):
            found.append((path, f"a Research ticket may only write {findings_file(number)}"))
        elif mode not in PLAIN:
            found.append((path, "it must be an ordinary file, not a link or a program"))
    return found
