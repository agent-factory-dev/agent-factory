"""The Ready gate: code decides whether a ticket may enter Ready. No model, and it changes nothing.

    text = render(onto, ticket)                # the issue body of a ticket from a shaper-result (control/contracts.py)
    found = problems(ctx, item)                # [] = pass; else one line per thing to fix, for the next shaping try
    found = check(ctx, kind, body, fields)     # the same for a ticket that has no issue yet (`factory ticket file`)
    found = link_problems(ctx, item, numbers)  # the same for the issues a ticket says it waits for, before they are linked

`render` and `problems` are two sides of one format: `### <section>` headings from the job type (jobtypes.yaml), and one line
`- [ ] <what is true> (verify: <kind>: <how>)` per Done-when line. A hidden last line marks a body as shaped. Nothing else is added: the body goes into a public PR.
"""

import re
from http import HTTPStatus

from control.contracts import JOB, PRIORITY, SHAPED, SIZE, TARGET_REPO, key
from github import hierarchy, issues
from github.core import GHError

STEP = "Gate"  # lint: ok the step a move into Ready goes through (states.yaml)
DONE_WHEN = "Done when"
VERIFY = ("test", "command", "file", "url", "review")  # how a Done-when line can be checked
BY_RUNNING = VERIFY[:2]
GONE = (HTTPStatus.NOT_FOUND, HTTPStatus.GONE)
NO_ORIGIN = "the copy of the code that the factory works in has no `origin` remote. The check must name the default branch itself, as in `git diff main...HEAD`, and not fetch, pull or push"
NO_VARIABLE = (
    "a session may not run a command that sets an environment variable. Use a plain command, or a test that sets up the case itself"
)
_LINE = re.compile(r"- \[ \] \S.* \(verify: (\w+)(\W+\w.*)\)")
_ORIGIN = re.compile(  # the remote or a branch of it, not a folder with that name or a text to search for
    r"""(?<!['"])\bgit\ (?!grep)(?:(?!\ --\ )[^`|;&,])*?(?:[\s'"^:]|\.\.|remotes/)origin(?=/|\.\.|\.?(?:[\s`'");&|,]|$))  # in a git command
    | \s--[\w-]+[ =]['"]?origin/\w                                    # the value of another tool's option
    | (?<![\w/='"-])origin/(?:main|master|HEAD)(?![\w/]|\.\w)         # in words: the diff against origin/main
    """,
    re.VERBOSE,
)
_VARIABLE = re.compile(
    r"(?:^\W*|[`|;&(]\s*)(?:(?:env|export)\s+)?[A-Z_][A-Z0-9_]*=(?:'[^']*'|\"[^\"]*\"|[^\s`'\"]*)(?:\s+[\w./-]|\s*[;&])"
)  # NAME=value before a command


def _one_line(text):
    return " ".join(text.split())


def render(onto, ticket):
    """The issue body. A section the ticket lacks is left out, so the gate reports it."""
    lines = [f"- [ ] {_one_line(d['line'])} (verify: {_one_line(d['verify'])})" for d in ticket["done_when"]]
    texts = {**ticket["sections"], DONE_WHEN: "\n".join(lines)}
    names = list(dict.fromkeys([*onto.jobtypes[ticket["job_type"]]["required-sections"], *texts]))
    return "\n\n".join([*(f"### {n}\n\n{texts[n].strip()}" for n in names if n in texts), SHAPED])


def is_shaped(body):
    """Did `render` make this body? A person may have edited it since."""
    return SHAPED in (body or "")


def text_of(body):
    """The body without the mark."""
    return (body or "").replace("\r\n", "\n").replace(SHAPED, "").strip()  # GitHub's web editor saves CRLF


def sections(body, names):
    """{name: text} of the wanted headings. Only a wanted heading ends a section: its text may hold headings of its own."""
    found, now = {}, None
    for line in text_of(body).splitlines():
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
    parts = [(line, _LINE.fullmatch(line)) for line in lines]
    kinds = [(line, m[1] if m else None) for line, m in parts]
    found = [
        f"'{line}' does not say how it is verified: it must read '- [ ] <what is true> (verify: <{'|'.join(VERIFY)}>: <how>)'"
        for line, kind in kinds
        if kind not in VERIFY
    ]
    found += [f"'{line}' cannot be checked as written: {NO_ORIGIN}" for line, m in parts if m and _ORIGIN.search(m[2])]
    found += [
        f"'{line}' cannot be checked as written: {NO_VARIABLE}" for line, m in parts if m and m[1] in BY_RUNNING and _VARIABLE.search(m[2])
    ]
    if job == JOB.FIX and not any(kind in BY_RUNNING for _, kind in kinds):
        found.append(
            f"a {job} needs a '{DONE_WHEN}' line verified by a {' or '.join(BY_RUNNING)}: it fails before the fix and passes after"
        )
    return found


def problems(ctx, item):
    """Why the issue, as it is on GitHub now, is not a Ready ticket. [] means it is one."""
    issue = issues.get(ctx.core, *ctx.issue(item))
    return check(ctx, (issue["type"] or {}).get("name"), issue["body"], ctx.fields(item))


def check(ctx, kind, body, fields):
    """`kind`: the issue type's name. `fields`: Priority, Size and Target repo, by name."""
    job = next((n for n, j in ctx.onto.jobtypes.items() if j["github-type"] == kind), None)
    found = [f"its field {f} is not set" for f in (PRIORITY, SIZE, TARGET_REPO) if not fields.get(f)]
    if fields.get(TARGET_REPO) and fields[TARGET_REPO] not in ctx.cfg["enabled_repos"]:
        found.append(f"the factory does not work on {fields[TARGET_REPO]}, only on {', '.join(ctx.cfg['enabled_repos'])}")
    if job not in ctx.cfg["job_types"]:
        what = f"the factory does not build an issue of the type {kind}" if kind else "the issue type is not set"
        return [*found, f"{what}. Set it to one of: {', '.join(ctx.cfg['job_types'])}"]
    wanted = ctx.onto.jobtypes[job]["required-sections"]
    texts = sections(body, wanted)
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
            found.append(f"this ticket waits for #{n}, but there is no such issue")
            continue
        if me in _waits_for(ctx, repo, n):
            found.append(f"this ticket waits for #{n}, and #{n} waits for #{key(item)[1]}, so neither could start")
    return found


def _waits_for(ctx, repo, number):
    """`number` and every issue it waits for, directly or through others."""
    seen, ask = {number}, [number]
    while ask:
        new = {i["number"] for i in hierarchy.blocked_by(ctx.core, repo, ask.pop())} - seen
        seen |= new
        ask += new
    return seen
