"""What the build stage does differently for a Research ticket. Not a stage itself (the name starts with `_`).

Its session is a researcher (agents/v1/researcher.md), which may read the web; its PR holds findings in FOLDER and nothing else; its
follow-ups are filed with a Source of their own. The checker, CI and the merge treat it like any other ticket."""

from lib import denypaths
from lib.v1.contracts import JOB
from lib.v1.gh import hierarchy

ROLE = "researcher"
FOLDER = "docs/research"


def is_research(ctx, issue):
    return (issue["type"] or {}).get("name") == ctx.onto.jobtypes[JOB.RESEARCH]["github-type"]


def task(ctx, item):
    """The prompt lines only a researcher gets. A session that continues a ticket is told which follow-ups an earlier one gave."""
    repo, number = ctx.issue(item)
    text = [f"Write the findings to one file, {FOLDER}/{number}-<short-name>.md. A change outside {FOLDER}/ is refused."]
    filed = [i["title"] for i in hierarchy.sub_issues(ctx.core, repo, number)]
    if filed:
        text += ["", "These follow-ups are filed already, leave them out of yours:", *(f"- {title}" for title in filed)]
    return text


def outside(read, base, tip):
    """[(path, why)] of what the change touches outside FOLDER, in the form of denypaths.problems."""
    return [(path, f"not in {FOLDER}/") for path, *_ in denypaths.changes(read, base, tip) if not path.startswith(f"{FOLDER}/")]
