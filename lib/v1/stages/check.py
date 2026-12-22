"""Check stage: a Claude session that only reads judges the PR's diff against the ticket, and code acts on its verdict.

PASS -> CI. FAIL -> Sent back, Rounds + 1 (past max_rounds: Blocked). The verdict is kept as a comment on the issue.
A session that was lost or gave no usable verdict is started once more in the same round; the workdir in the claim says which
of the two it is, so a restarted loop knows it too.
The prompt is agents/v1/checker.md plus the criteria of the ticket's job type (core/ontology-v1/jobtypes.yaml).
"""

import re

from lib.v1 import ontology
from lib.v1.contracts import (  # fmt: skip
    LIMIT,
    REASON,
    ROUNDS,
    STATE,
    USAGE_LIMIT,
    add_note,
    block,
    iso,
    limited_until,
    parse_note,
    parse_ref,
    read_claim,
    send_back,
    update_claim,
)
from lib.v1.gh import issues, pulls
from lib.v1.runner import SessionResult, poll_session, session_dir, session_of, start_session
from lib.v1.stages import STAGE_DIR

handles = [STATE.CHECKING]

ROLE, NOTE = "checker", "checker-verdict"
BRIEF = STAGE_DIR.parents[2] / "agents" / "v1" / "checker.md"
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
        _start(ctx, item, claim, issue, second, retries=1)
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
    until = limited_until(ctx)
    if until:  # the wait can be longer than the Checking limit, so it does not wait here
        block(ctx, item, REASON.OUTSIDE_DOWN, "the Claude login is at its usage limit", error=USAGE_LIMIT, retry_at=iso(until))
        return
    inputs = {
        "files": {
            "ticket.md": f"# {issue['title']}\n\n{issue['body']}",
            "diff.patch": pulls.diff(ctx.core, *parse_ref(claim["pr"])).strip() or "(this PR changes no file)",
        },
        "repo": parse_ref(claim["pr"])[0],
        "branch": claim["branch"],
        "seconds": ctx.cfg["limits_seconds"][LIMIT.CHECKING],
    }
    handle = start_session(ctx, ROLE, _prompt(ctx, issue), workdir, inputs)
    counts = {**claim["counts"], "checker-retries": claim["counts"].get("checker-retries", 0) + retries}
    update_claim(ctx, item, session=handle, step=ROLE, counts=counts)


def _prompt(ctx, issue):
    kind = (issue["type"] or {}).get("name")
    jobs = {job["github-type"]: job for job in ctx.onto.jobtypes.values()}
    if kind not in jobs:
        raise ontology.UnknownName("issue type", kind, jobs)
    criteria = "\n".join(f"- {c}" for c in jobs[kind]["checker-criteria"])
    lines = "\n".join(f"{i}. {line}" for i, line in enumerate(_done_when(issue), 1))
    brief = BRIEF.read_text(encoding="utf-8")
    return f"{brief}\n## Criteria for this job type ({kind})\n\n{criteria}\n\n## The ticket's Done-when lines\n\n{lines}\n"


def _done_when(issue):
    """The list items of the ticket's "Done when" section."""
    section = re.search(r"^#+ *done when *$(.*?)(?=^#|\Z)", issue["body"].replace("\r", ""), re.IGNORECASE | re.MULTILINE | re.DOTALL)
    return re.findall(r"^(?:[-*]|\d+\.) +(?:\[.\] +)?(.+)$", section[1], re.MULTILINE) if section else []


def _missed(issue, result):
    """Why a PASS does not count: it skipped a line of the ticket. None when it judged them all."""
    want, have = len(_done_when(issue)), len(result["lines"])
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
