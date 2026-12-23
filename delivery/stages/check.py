"""Check stage: a second Claude session runs the PR's change in a clone of its own and judges it against the ticket; code acts on its verdict.

PASS -> CI. FAIL -> Sent back, Rounds + 1 (past max_rounds: Blocked). The verdict is kept as a comment on the issue, with the
commit that was judged: ci and merge send an item back here when its PR holds anything else.
A session that was lost or gave no usable verdict is started once more in the same round; the workdir in the claim says which
of the two it is, so a restarted loop knows it too.
While the Claude login is at its usage limit, or Claude is down, nothing is started and the item waits. The Checking time limit and its one re-run belong to
control/stages/timeouts.py: a checker it stopped is a lost one here, so the session gets no time limit of its own.
Nothing the session writes is taken out of its clone but the verdict (delivery/session.py), and that counts only for the commit it was
given (`_moved`). That commit is read before the diff. The session does not run when the branch is on another one, and its diff.patch is made from it.
A PASS counts only when it names what was run for each line, enough cases of the checker's own (`checker-cases` of the job type),
and the builder's claims it compared (`_missed`).
The checker's brief is agents/roles/checker.md, which the session runner loads by role. The prompt made here adds what differs per
ticket: its Done-when lines and the criteria of its job type (core/ontology-v1/jobtypes.yaml).
The ticket's text is not rewritten when a person answers a question on it, so the checker reads the comments too (`_comments`).
"""

import re

from control.contracts import (  # fmt: skip
    CLAUDE_DOWN,
    REASON,
    ROUNDS,
    STATE,
    USAGE_LIMIT,
    add_note,
    block,
    limited_until,
    parse_note,
    parse_ref,
    quiet,
    read_claim,
    render_note,
    send_back,
    session_failed,
    type_missing,
    update_claim,
)
from delivery.runner import SessionResult, poll_session, session_dir, session_of, start_session
from delivery.stages import _pr
from github import issues, pulls
from github.core import GHError

handles = [STATE.CHECKING]

ROLE, NOTE = "checker", "checker-verdict"
NOT_FOUND = 404  # GitHub's answer for the access of a user it does not know  # lint: ok an HTTP status
MAY_WRITE = ("admin", "write")  # GitHub's names; it gives the role "maintain" as write and "triage" as read
TOO_LARGE = 406  # GitHub's answer for a diff over its size limit  # lint: ok an HTTP status
BAD_RESULT = "bad-result"
RETRIED = ("lost", BAD_RESULT)
COMMENT = 65_536  # characters; GitHub refuses a longer comment  # lint: ok
LENGTHS = (2000, 500, 100)  # characters a text of a verdict may keep: the first that makes the comment fit  # lint: ok
BLOCKS = {  # others: keeps-failing
    USAGE_LIMIT: REASON.OUTSIDE_DOWN,
    CLAUDE_DOWN: REASON.OUTSIDE_DOWN,
    "api-error": REASON.OUTSIDE_DOWN,
    "needs-login": REASON.NEEDS_ACCESS,
}


def run(ctx, item):
    claim = read_claim(ctx, item)[1]
    if (claim["worker"], claim["host"]) != (ctx.worker, ctx.host):
        return  # another loop is checking it
    issue = issues.get(ctx.core, *ctx.issue(item))
    rounds = int(ctx.fields(item).get(ROUNDS) or 0)
    again = claim["counts"].get(_pr.CHECKED_AGAIN, 0)
    n = f"{rounds}.{again}" if again else rounds  # a round that is checked again needs another session
    first, second = (session_dir(ctx, claim["run_id"], ROLE, m) for m in (n, f"{n}-1"))
    retry = session_of(claim, second)
    handle = retry or session_of(claim, first)
    if handle is None:
        _start(ctx, item, claim, issue, first)
        return
    got = poll_session(ctx, handle)
    if got is None:
        return
    if got.ok and (missed := _moved(ctx, claim, got) or _missed(ctx, issue, got.result)):
        got = SessionResult(ok=False, usage=got.usage, error=BAD_RESULT, why=missed)
    if not got.ok and got.error in RETRIED and not retry:
        if _start(ctx, item, claim, issue, second, retries=1):
            ctx.event(item, "checker retry", f"{got.error}: {got.why}", **got.usage)
    elif not got.ok:
        why = f"the work could not be checked: {session_failed(got.error, got.why)}"
        block(ctx, item, BLOCKS.get(got.error, REASON.KEEPS_FAILING), why, error=got.error, retry_at=got.retry_at, **got.usage)
    else:
        got.result = _tidy(got.result, handle["workdir"].rpartition("/")[2])
        _keep(ctx, item, got.result | {"commit": got.commit}, handle)  # code says which commit, never the session
        if got.verdict == "PASS":
            ctx.move(item, STATE.CI, "checker PASS", **got.usage)
        else:
            send_back(ctx, item, ROLE, _reasons(got.result), **got.usage)


def _start(ctx, item, claim, issue, workdir, retries=0):
    """True when a session was started. Not at a usage limit (the item waits), and not for a ticket or diff nobody can judge (Blocked)."""
    if limited_until(ctx):
        return False
    wanted = _done_when(issue)
    if not wanted:
        block(ctx, item, REASON.NEEDS_DECISION, "the ticket has no list under `Done when`, so nobody can check the work. Add one")
        return False
    kind = (issue["type"] or {}).get("name")
    job = _job(ctx, issue)
    if job is None:
        block(ctx, item, REASON.NEEDS_DECISION, type_missing(ctx, kind))
        return False
    try:
        pr = pulls.get(ctx.core, *parse_ref(claim["pr"]))  # before the diff: a later push leaves the branch off this commit
        diff = pulls.diff(ctx.core, *parse_ref(claim["pr"]))  # refused when too large; the runner writes diff.patch again
    except GHError as e:
        if e.status != TOO_LARGE:
            raise
        block(
            ctx,
            item,
            REASON.KEEPS_FAILING,
            "the change is too large for GitHub to show, so it cannot be checked. Make this ticket smaller, and give the factory the rest as new ideas, with `/braindump` in Claude Code",
        )
        return False
    inputs = {
        "files": {
            "ticket.md": f"# {issue['title']}\n\n{issue['body']}",
            "diff.patch": diff.strip() or "(this PR changes no file)",
            "pull-request.md": pr["body"] or "(this PR has no text)",
            "comments.md": _comments(ctx, item) or "(nobody has commented on this ticket)",  # always there: the change may hold a false one
        },
        "repo": parse_ref(claim["pr"])[0],
        "branch": claim["branch"],
        "commit": pr["head"]["sha"],  # the only one a verdict can be about
        "base": pr["base"]["ref"],
    }
    handle = start_session(ctx, ROLE, _prompt(kind, job, wanted), workdir, inputs)
    counts = {**claim["counts"], "checker-retries": claim["counts"].get("checker-retries", 0) + retries}
    update_claim(ctx, item, session=handle, step=ROLE, counts=counts)
    return True


def _comments(ctx, item):
    """What was said on the ticket, oldest first: the comments the builder gets, each under a heading that says who wrote it and whether
    it counts as an answer: a person who may answer wrote it (`_may_answer`), and the ticket's text was not changed after it. Every line
    of a comment is quoted, so that no comment can hold such a heading."""
    repo, number = ctx.issue(item)
    said = [c for c in issues.comments(ctx.core, repo, number) if not c["body"].startswith("<!--")]  # not the factory's own
    writers = [c.get("user") or {} for c in said]  # GitHub may give none for a deleted user
    may = {login: _may_answer(ctx, repo, u) for login, u in {u.get("login"): u for u in writers}.items()}
    edited = issues.body_edited_at(ctx.core, repo, number) if any(may.values()) else None
    parts = []
    for n, (c, u) in enumerate(zip(said, writers, strict=True), 1):
        login = u.get("login")
        old = may[login] and edited and c["updated_at"] < edited  # GitHub writes both times in the same way, in UTC
        counts = "does not count, the ticket's text was changed after it" if old else "counts" if may[login] else "does not count"
        text = "\n".join(f"> {line}".rstrip() for line in c["body"].splitlines())
        parts.append(f"## Comment {n}, by {login or 'a deleted user'}: {counts}\n\n{text}\n")
    return "\n".join(parts)


def _may_answer(ctx, repo, user):
    """Is this a person with write access to the ticket's repository? Not an App, and not the machine user the factory acts as."""
    if user.get("type") != "User":
        return False
    if ctx.core.identity == "machine-user" and ctx.core.rest("GET", "/user")["login"] == user["login"]:
        return False
    try:
        return ctx.core.rest("GET", f"/repos/{repo}/collaborators/{user['login']}/permission")["permission"] in MAY_WRITE
    except GHError as e:
        if e.status != NOT_FOUND:
            raise  # the next tick tries again: without the answer, right work would be sent back
        return False


def _job(ctx, issue):
    kind = (issue["type"] or {}).get("name")
    return next((j for j in ctx.onto.jobtypes.values() if j["github-type"] == kind), None)


def _prompt(kind, job, wanted):
    criteria = "\n".join(f"- {c}" for c in job["checker-criteria"])
    lines = "\n".join(f"{i}. {line}" for i, line in enumerate(wanted, 1))
    return (
        "Judge the change in diff.patch against the ticket in ticket.md. What the builder says about it is in pull-request.md.\n\n"
        f"## The ticket's Done-when lines\n\n{lines}\n\n## Criteria for this job type ({kind})\n\n{criteria}\n\n"
        f"A PASS needs a command and its result for every line, at least {job['checker-cases']} cases of your own, and the claims you compared.\n"
    )


FENCE = re.compile(r" *(```+|~~~+)[^`]*")
HEADING = re.compile(r"(?P<marks>#+) +(?P<title>.+)|\*\*(?P<bold>.+)\*\*:?")
ITEM = re.compile(r"( *)(?:[-*+]|\d+[.)]) +(?:\[.\] +)?(.+)")


def _done_when(issue):
    """The ticket's Done-when lines: the list items of that section, each with its wrapped and nested lines, or the section's plain
    lines when it has no list. Code blocks and headings inside it are left out."""
    items, plain, own, fence, indent, open_item = [], [], None, None, 0, False
    for line in (issue["body"] or "").splitlines():
        text = line.strip()
        if m := FENCE.fullmatch(line):
            fence = m[1][0] if fence is None else None if m[1][0] == fence else fence
            continue
        if fence:
            continue
        if m := HEADING.fullmatch(text):
            level = len(m["marks"]) if m["marks"] else float("inf")  # a bold line is the lowest heading
            if own is not None and level <= own:
                break
            if own is None and (m["title"] or m["bold"]).strip(" :*#").lower() == "done when":
                own = level
            continue
        if own is None or text == "_No response_":  # what GitHub writes for an empty form field
            continue
        m = ITEM.fullmatch(line.rstrip())
        if m and (not items or len(m[1]) <= indent):
            items.append(m[2])
            indent, open_item = len(m[1]), True
        elif items and text and (open_item or line.startswith(" ")):
            items[-1] += f" {text}"
        elif text:
            plain.append(text)
        else:
            open_item = False
    return items or plain


def _moved(ctx, claim, got):
    """Why a verdict does not count for the PR as it is now: its branch has another commit than the session was given. Else None."""
    head = pulls.get(ctx.core, *parse_ref(claim["pr"]))["head"]["sha"]
    return (
        None if got.commit == head else f"{claim['branch']} went from {(got.commit or 'nothing')[:10]} to {head[:10]} while it was checked"
    )


def _missed(ctx, issue, result):
    """Why a PASS does not count: it left out a line of the ticket, or does not show what was run. None when it is complete."""
    if result["verdict"] != "PASS":
        return None
    wanted = _done_when(issue)
    left_out = [str(i) for i, line in enumerate(wanted, 1) if not any(_judges(x["line"].strip(), i, line) for x in result["lines"])]
    if left_out:
        return f"PASS, but Done-when line {', '.join(left_out)} of {len(wanted)} was not judged"
    if not_run := [x["line"] for x in result["lines"] if not (x["command"] and x["result"])]:
        return f"PASS, but it names no command and result for: {'; '.join(not_run)}"
    job = _job(ctx, issue)
    if job is None:
        return "the ticket has lost its type"  # the retry blocks it, with what to do
    if (n := len({x["case"] for x in result["cases"]})) < job["checker-cases"]:
        return f"PASS with {n} cases of the checker's own, and it needs {job['checker-cases']}"
    if not result["claims"]:
        return "PASS, but nothing the builder says about the change was compared with what it does"
    return None


def _tidy(result, name):
    """A verdict without the paths of the session's folders, which are gone, and with its texts cut so that it fits a comment, where
    most of it stands twice: as data and for a person."""
    for longest in LENGTHS:
        tidy = _cut(result, name, longest)
        if 2 * len(render_note(NOTE, tidy, "")) < COMMENT:
            break
    return tidy


def _cut(value, name, longest):
    if isinstance(value, dict):
        return {k: _cut(v, name, longest) for k, v in value.items()}
    if isinstance(value, list):
        return [_cut(v, name, longest) for v in value]
    if not isinstance(value, str):
        return value
    text = re.sub(rf"/[^\s:='\"]*/{re.escape(name)}(-files)?/?", lambda m: "$TMPDIR/" if m[1] else "./", value)
    text = re.sub(r"(?:/private)?/tmp/af-[0-9a-f]{8}(?:/claude-\d+)?/?", "$TMPDIR/", text)  # wall.session_temp
    return text if len(text) <= longest else f"{text[:longest]} (cut)"


def _reasons(result):
    """What the builder must fix: the checker's reasons, each case that failed, and each claim that does not hold."""
    cases = [
        f"This case fails: {x['case']}\n  Run: {x['command']}\n  Expected: {x['expected']}\n  Actual: {x['actual']}"
        for x in result["cases"]
        if not x["passed"]
    ]
    claims = [f'This says more than the change does: "{x["claim"]}" ({x["why"]})' for x in result["claims"] if not x["holds"]]
    return [*result["reasons"], *cases, *claims]


def _judges(entry, number, line):
    """Is this entry of the verdict about that line? By its number, or without one by how it starts."""
    m = re.match(r"(\d+)[.)] ", entry)
    if m:
        return int(m[1]) == number
    return line.lower().startswith(entry.lower()) or entry.lower().startswith(line.lower())


def _keep(ctx, item, result, handle):
    """The verdict as a comment, once per session: a kill before the move brings the stage here again."""
    mark = f"Session: {handle['workdir'].rpartition('/')[2]}"  # hidden; older comments show it as their last line
    for c in issues.comments(ctx.core, *ctx.issue(item)):
        note = parse_note(c["body"])
        if note and note[0] == NOTE and c["body"].removesuffix(" -->").endswith(mark):
            return
    lines = "\n".join(f"- {'met' if x['met'] else '**not met**'}: {quiet(x['line'])} ({quiet(x['why'])})" for x in result["lines"])
    head = "The work passed the check." if result["verdict"] == "PASS" else "The check found something to fix."
    then = (
        f"Next come the automatic tests and the merge. If the merge is yours to do, the card moves to {STATE.YOUR_MERGE}."
        if result["verdict"] == "PASS"
        else "The next comment says what happens now."
    )
    ran = "\n".join(f"- {'works' if x['passed'] else '**fails**'}: {quiet(x['case'])}" for x in result["cases"])
    false = "\n".join(f"- {quiet(x['claim'])} ({quiet(x['why'])})" for x in result["claims"] if not x["holds"])
    text = f"**{head}** A second Claude session ran it and compared it with this ticket. {then}\n\n{quiet(result['summary'])}\n\n{lines}"
    text += f"\n\nIt also tried:\n{ran}" if ran else ""
    text += f"\n\nSaid about the work, but not so:\n{false}" if false else ""
    add_note(ctx, item, NOTE, result, f"{text}\n\n<!-- {mark} -->")
