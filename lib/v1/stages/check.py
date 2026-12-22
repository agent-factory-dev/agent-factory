"""Check stage: a Claude session that only reads judges the PR's diff against the ticket, and code acts on its verdict.

PASS -> CI. FAIL -> Sent back, Rounds + 1 (past max_rounds: Blocked). The verdict is kept as a comment on the issue.
A session that was lost or gave no usable verdict is started once more in the same round; the workdir in the claim says which
of the two it is, so a restarted loop knows it too.
While the Claude login is at its usage limit nothing is started and the item waits. The Checking time limit and its one re-run belong to
stages/timeouts.py: a checker it stopped is a lost one here, so the session gets no time limit of its own.
The checker's brief is agents/v1/checker.md, which the session runner loads by role. The prompt made here adds what differs per
ticket: its Done-when lines and the criteria of its job type (core/ontology-v1/jobtypes.yaml).
"""

import re

from lib.v1 import ontology
from lib.v1.contracts import (  # fmt: skip
    REASON,
    ROUNDS,
    STATE,
    USAGE_LIMIT,
    add_note,
    block,
    limited_until,
    parse_note,
    parse_ref,
    read_claim,
    send_back,
    update_claim,
)
from lib.v1.gh import issues, pulls
from lib.v1.gh.core import GHError
from lib.v1.runner import SessionResult, poll_session, session_dir, session_of, start_session

handles = [STATE.CHECKING]

ROLE, NOTE = "checker", "checker-verdict"
TOO_LARGE = 406  # GitHub's answer for a diff over its size limit  # lint: ok an HTTP status
BAD_RESULT = "bad-result"
RETRIED = ("lost", BAD_RESULT)
BLOCKS = {USAGE_LIMIT: REASON.OUTSIDE_DOWN, "api-error": REASON.OUTSIDE_DOWN, "needs-login": REASON.NEEDS_ACCESS}  # others: keeps-failing


def run(ctx, item):
    claim = read_claim(ctx, item)[1]
    if (claim["worker"], claim["host"]) != (ctx.worker, ctx.host):
        return  # another loop is checking it
    issue = issues.get(ctx.core, *ctx.issue(item))
    rounds = int(ctx.fields(item).get(ROUNDS) or 0)
    first, second = (session_dir(ctx, claim["run_id"], ROLE, n) for n in (rounds, f"{rounds}-1"))
    retry = session_of(claim, second)
    handle = retry or session_of(claim, first)
    if handle is None:
        _start(ctx, item, claim, issue, first)
        return
    got = poll_session(ctx, handle)
    if got is None:
        return
    if got.ok and (missed := _missed(issue, got.result)):
        got = SessionResult(ok=False, usage=got.usage, error=BAD_RESULT, why=missed)
    if not got.ok and got.error in RETRIED and not retry:
        if _start(ctx, item, claim, issue, second, retries=1):
            ctx.event(item, "checker retry", f"{got.error}: {got.why}", **got.usage)
    elif not got.ok:
        why = f"checker session, {got.error}: {got.why}"
        block(ctx, item, BLOCKS.get(got.error, REASON.KEEPS_FAILING), why, error=got.error, retry_at=got.retry_at, **got.usage)
    else:
        _keep(ctx, item, got.result, handle)
        if got.verdict == "PASS":
            ctx.move(item, STATE.CI, "checker PASS", **got.usage)
        else:
            send_back(ctx, item, ROLE, got.result["reasons"], **got.usage)


def _start(ctx, item, claim, issue, workdir, retries=0):
    """True when a session was started. Not at a usage limit (the item waits), and not for a ticket or diff nobody can judge (Blocked)."""
    if limited_until(ctx):
        return False
    wanted = _done_when(issue)
    if not wanted:
        block(ctx, item, REASON.NEEDS_DECISION, "the ticket has no Done-when lines to check against; add them")
        return False
    try:
        diff = pulls.diff(ctx.core, *parse_ref(claim["pr"]))
    except GHError as e:
        if e.status != TOO_LARGE:
            raise
        block(ctx, item, REASON.KEEPS_FAILING, "the PR is too large for GitHub to show its diff, so it cannot be checked; split the ticket")
        return False
    inputs = {
        "files": {
            "ticket.md": f"# {issue['title']}\n\n{issue['body']}",
            "diff.patch": diff.strip() or "(this PR changes no file)",
        },
        "repo": parse_ref(claim["pr"])[0],
        "branch": claim["branch"],
    }
    handle = start_session(ctx, ROLE, _prompt(ctx, issue, wanted), workdir, inputs)
    counts = {**claim["counts"], "checker-retries": claim["counts"].get("checker-retries", 0) + retries}
    update_claim(ctx, item, session=handle, step=ROLE, counts=counts)
    return True


def _prompt(ctx, issue, wanted):
    kind = (issue["type"] or {}).get("name")
    jobs = {job["github-type"]: job for job in ctx.onto.jobtypes.values()}
    if kind not in jobs:
        raise ontology.UnknownName("issue type", kind, jobs)
    criteria = "\n".join(f"- {c}" for c in jobs[kind]["checker-criteria"])
    lines = "\n".join(f"{i}. {line}" for i, line in enumerate(wanted, 1))
    return (
        "Judge the change in diff.patch against the ticket in ticket.md.\n\n"
        f"## The ticket's Done-when lines\n\n{lines}\n\n## Criteria for this job type ({kind})\n\n{criteria}\n"
    )


def _done_when(issue):
    """The ticket's Done-when lines: the list items of that section, or its lines when it has no list. Code blocks are not lines."""
    body = re.sub(r"^ *(```|~~~).*?(?:^ *\1[^\n]*$|\Z)", "", (issue["body"] or "").replace("\r", ""), flags=re.MULTILINE | re.DOTALL)
    section = re.search(r"^(?:#+ *|\*\*)done when:?(?:\*\*)?:? *$(.*?)(?=^#|\Z)", body, re.IGNORECASE | re.MULTILINE | re.DOTALL)
    if not section:
        return []
    items = re.findall(r"^(?:[-*+]|\d+[.)]) +(?:\[.\] +)?(.+)$", section[1], re.MULTILINE)
    return items or [line.strip() for line in section[1].splitlines() if line.strip()]


def _missed(issue, result):
    """Why a PASS does not count: it skipped a line of the ticket. None when it judged them all."""
    want, have = len(_done_when(issue)), len({x["line"].strip() for x in result["lines"]})
    return f"PASS, but it judged {have} of {want} Done-when lines" if result["verdict"] == "PASS" and have < want else None


def _keep(ctx, item, result, handle):
    """The verdict as a comment, once per session: a kill before the move brings the stage here again."""
    mark = f"Session: {handle['workdir'].rpartition('/')[2]}"
    for c in issues.comments(ctx.core, *ctx.issue(item)):
        note = parse_note(c["body"])
        if note and note[0] == NOTE and c["body"].endswith(mark):
            return
    lines = "\n".join(f"- {'met' if x['met'] else '**not met**'}: {x['line']} ({x['why']})" for x in result["lines"])
    add_note(ctx, item, NOTE, result, f"**Checker: {result['verdict']}.** {result['summary']}\n\n{lines}\n\n{mark}")
