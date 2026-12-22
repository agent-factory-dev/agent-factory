"""The Ready gate: code decides whether a shaped ticket may enter Ready. No model, and it changes nothing.

    text = render(onto, ticket, before(issue))  # the issue body of a ticket from a shaper-result (lib/v1/contracts.py)
    found = problems(ctx, item)                # [] = pass; else one line per thing to fix, for the next shaping try
    found = link_problems(ctx, item, numbers)  # the same for the issues a ticket says it waits for, before they are linked

`render` and `problems` are two sides of one format: `### <section>` headings from the job type (jobtypes.yaml), and one line
`- [ ] <what is true> (verify: <kind>: <how>)` per Done-when line. The title and text the issue had before go in a folded part at the end.
"""

import re
from http import HTTPStatus

from lib.v1.contracts import JOB, PRIORITY, SIZE, TARGET_REPO, key
from lib.v1.gh import hierarchy, issues
from lib.v1.gh.core import GHError

STEP = "Gate"  # lint: ok the step a move into Ready goes through (states.yaml)
DONE_WHEN = "Done when"
VERIFY = ("test", "command", "file", "url", "review")  # how a Done-when line can be checked
BY_RUNNING = VERIFY[:2]
GONE = (HTTPStatus.NOT_FOUND, HTTPStatus.GONE)
_LINE = re.compile(r"- \[ \] \S.* \(verify: (\w+)\W+\w.*\)")
_ORIGINAL = "\n\n<details><summary>The text before shaping</summary>\n\n"
_END = "\n\n</details>"


def _one_line(text):
    return " ".join(text.split())


def render(onto, ticket, before=None):
    """The issue body. A section the ticket lacks is left out, so the gate reports it. `before`: (title, text), see `before()`."""
    lines = [f"- [ ] {_one_line(d['line'])} (verify: {_one_line(d['verify'])})" for d in ticket["done_when"]]
    texts = {**ticket["sections"], DONE_WHEN: "\n".join(lines)}
    names = list(dict.fromkeys([*onto.jobtypes[ticket["job_type"]]["required-sections"], *texts]))
    body = "\n\n".join(f"### {n}\n\n{texts[n].strip()}" for n in names if n in texts)
    return f"{body}{_ORIGINAL}# {before[0]}\n\n{before[1]}".strip() + _END if before else body


def _parts(body):
    """(the shaped text, the text before shaping or None)"""
    body = (body or "").replace("\r\n", "\n")  # GitHub's web editor saves CRLF
    shaped, folded, before = body.rpartition(_ORIGINAL)
    return (shaped, before.strip().removesuffix(_END.strip()).strip()) if folded else (body, None)


def before(issue):
    """(title, text) the issue had before it was shaped, however often it was shaped since."""
    text, old = _parts(issue["body"])
    if old is None:
        return issue["title"], text.strip()
    title, _, text = old.partition("\n")
    return title.removeprefix("# "), text.strip()


def shaped(issue):
    """The ticket as it is now, without the folded part; None when the issue was not shaped yet."""
    text, old = _parts(issue["body"])
    return None if old is None else text.strip()


def sections(body, names):
    """{name: text} of the wanted headings. Only a wanted heading ends a section: its text may hold headings of its own."""
    found, now = {}, None
    for line in _parts(body)[0].splitlines():
        heading = line.removeprefix("### ").strip()
        if line.startswith("### ") and heading in names:
            now = heading
            found.setdefault(now, [])
        elif now:
            found[now].append(line)
    return {n: "\n".join(lines).strip() for n, lines in found.items()}


def _done_when(job, text):
    """What is wrong with the Done-when lines."""
    lines = [line.strip() for line in re.split(r"(?m)^#", text)[0].splitlines() if line.strip()]  # up to the next heading
    if not lines:
        return [f"section '{DONE_WHEN}' has no lines"]
    kinds = [(line, m[1] if (m := _LINE.fullmatch(line)) else None) for line in lines]
    found = [
        f"'{line}' does not say how it is verified: it must read '- [ ] <what is true> (verify: <{'|'.join(VERIFY)}>: <how>)'"
        for line, kind in kinds
        if kind not in VERIFY
    ]
    if job == JOB.FIX and not any(kind in BY_RUNNING for _, kind in kinds):
        found.append(
            f"a {job} needs a '{DONE_WHEN}' line verified by a {' or '.join(BY_RUNNING)}: it fails before the fix and passes after"
        )
    return found


def problems(ctx, item):
    """Why the issue, as it is on GitHub now, is not a Ready ticket. [] means it is one."""
    issue, fields = issues.get(ctx.core, *ctx.issue(item)), ctx.fields(item)
    kind = (issue["type"] or {}).get("name")
    job = next((n for n, j in ctx.onto.jobtypes.items() if j["github-type"] == kind), None)
    found = [f"{f} is not set" for f in (PRIORITY, SIZE, TARGET_REPO) if not fields.get(f)]
    if fields.get(TARGET_REPO) and fields[TARGET_REPO] not in ctx.cfg["enabled_repos"]:
        found.append(f"the factory does not work on {fields[TARGET_REPO]}, only on {', '.join(ctx.cfg['enabled_repos'])}")
    if job not in ctx.cfg["job_types"]:
        return [*found, f"issue type {kind} is not a job type the factory works ({', '.join(ctx.cfg['job_types'])})"]
    wanted = ctx.onto.jobtypes[job]["required-sections"]
    texts = sections(issue["body"], wanted)
    found += [f"section '{n}' is missing or empty" for n in wanted if n != DONE_WHEN and not texts.get(n)]
    return found + _done_when(job, texts.get(DONE_WHEN, ""))


def link_problems(ctx, item, numbers):
    """Why `item` cannot wait for these issues of its own repo: one does not exist, or already waits for `item` itself."""
    repo, me = ctx.issue(item)
    found = []
    for n in numbers:
        try:
            issues.get(ctx.core, repo, n)
        except GHError as e:
            if e.status not in GONE:
                raise
            found.append(f"blocked_by #{n}: there is no such issue")
            continue
        if me in _waits_for(ctx, repo, n):
            found.append(f"blocked_by #{n}: that one waits for #{key(item)[1]}, so neither could start")
    return found


def _waits_for(ctx, repo, number):
    """`number` and every issue it waits for, directly or through others."""
    seen, ask = {number}, [number]
    while ask:
        new = {i["number"] for i in hierarchy.blocked_by(ctx.core, repo, ask.pop())} - seen
        seen |= new
        ask += new
    return seen
