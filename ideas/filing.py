"""Files Dumps and Ideas as issues in the org's site repo. Code only: a Claude session writes a drop file instead (contracts.drop).

  file_dump(ctx, title, text, source)        a Dump: raw text, off the board
  file_idea(ctx, idea, source, parent)       an Idea: under its Dump or ticket, in Inbox
  check_drop(name, data)                     the checked contents of a drop file, without asking GitHub (`factory drop`)
  read_drop(ctx, path, kind)                 the same from the file, and its parent on GitHub; ContractError: it can never be used
  file_drop(ctx, name, data, written_at)     a drop file's Dump and Ideas

`file_drop` can be cut short anywhere and called again. Each issue it opens carries a mark (the file's name and a place in it), and
a second call looks for the marks on GitHub before it opens anything. A mark counts only in an issue that the factory's own
identity opened. Every Idea is written and linked before the first one
enters Inbox, so none is triaged or reworded while its file is still being filed.
"""

import contextlib
import json
from datetime import timedelta

import github
from control import board_fields, contracts, ontology, status
from control.contracts import CONFIDENCE, IMPACT, JOB, SIZE, SOURCE, SOURCE_FIELD, STATE, TARGET_REPO, ContractError
from github import hierarchy, issues
from github.core import GHError

IDEAS, RETHINK = "ideas", "rethink"  # the kinds of drop file; `rethink` is about an item that exists already
SHAPE = "shape"  # the rethink verdict that keeps the item
MAX_TITLE, MAX_BODY = 256, 65536  # GitHub's limits for an issue, in characters  # lint: ok
MAX_CHILDREN = 100  # GitHub's limit of sub-issues per issue  # lint: ok
GONE = (404, 410)  # lint: ok HTTP: no such issue, deleted issue
FILED = "<!-- factory:filed "  # how the mark of a drop file starts


def work_repo():
    return board_fields.spec()["site-repo"]


def by_hand(org, core):
    """A ctx for a command a person runs: it reads and writes single items, and has no list of cards and no site config."""
    github.connect(core, org, board_fields.spec()["title"])
    return contracts.Ctx(org=org, cfg={}, core=core, read_board=list)


# ---- one issue ----


def _mark(name, place):
    data = json.dumps({"file": name, "place": place}, sort_keys=True)
    return FILED + data.replace("<", "\\u003c").replace(">", "\\u003e") + " -->"


def _text(job, title, parts, mark=""):
    """(title, body) of an issue of this job type: its required sections, in order. Raises when GitHub would refuse them, and when
    text without a mark of its own ends in one: the factory opens the issue, so the mark would count."""
    sections = ontology.default().jobtypes[job]["required-sections"]
    body = "\n\n".join(f"### {name}\n\n{part.strip()}" for name, part in zip(sections, parts, strict=True))
    if mark:
        body += f"\n\n{mark}"
    elif body.rstrip().rpartition("\n")[2].startswith(FILED):
        raise ContractError(f"{job} {title[:40]!r}: the last line is the factory's mark of a filed drop file; take it out")
    _check_length(f"{job} {title[:40]!r}: the title", title, MAX_TITLE)
    _check_length(f"{job} {title[:40]!r}: the text", body, MAX_BODY)
    return title, body


def _check_length(what, text, most):
    if len(text) > most:
        raise ContractError(f"{what} has {len(text)} characters, GitHub takes {most}")


def _dump_text(dump, mark=""):
    return _text(JOB.DUMP, dump["title"], [dump["text"]], mark)


def _idea_text(idea, mark=""):
    return _text(JOB.IDEA, idea["title"], [idea["what"], idea["why"]], mark)


def _open(ctx, job, text):
    return issues.create(ctx.core, f"{ctx.org}/{work_repo()}", *text, ontology.default().jobtypes[job]["github-type"])


def _check_parent(ctx, parent):
    """The parent's issue number. Raises ContractError when it is not an issue of the site repo."""
    try:
        (repo, number), kind = contracts.key(parent), parent.rsplit(".", 2)[1]
    except ValueError:
        raise ContractError(f"parent {parent!r} is not a full name (repo.type.number)") from None
    if kind not in ontology.default().objects:
        raise ContractError(f"parent {parent}: {kind!r} is not an object type")
    if repo != work_repo():
        raise ContractError(f"parent {parent}: only an issue in {work_repo()} can have Ideas")
    try:
        issues.get(ctx.core, *ctx.issue(parent))
    except GHError as e:
        if e.status in GONE:
            raise ContractError(f"parent {parent} does not exist") from e
        raise
    return number


def _check_room(ctx, parent, count, marks):
    """The parent's issue number. Raises ContractError when it cannot take `count` more Ideas; those with one of `marks` are part of them."""
    number = _check_parent(ctx, parent)
    children = hierarchy.sub_issues(ctx.core, ctx.issue(parent)[0], number)
    others = len(children) - len(_own_marked(ctx, marks, children))
    if others + count > MAX_CHILDREN:
        raise ContractError(f"{parent} has {others} sub-issues; with {count} more it is over GitHub's limit of {MAX_CHILDREN}")
    return number


def _name(kind, issue):
    return ontology.full_name(work_repo(), kind, issue["number"])


@contextlib.contextmanager
def _half_done(item, issue):
    """Whoever files by hand must know that the issue is there when a later step fails: running the command again opens a second one."""
    try:
        yield
    except Exception as e:
        e.add_note(f"{item} was opened but not finished: {issue['html_url']}")
        raise


def _fields(idea, source):
    """{field: value} of an Idea: its Source, and what its author gave of the scores and the target repo."""
    scores = idea["scores"]
    have = {
        SOURCE_FIELD: source,
        IMPACT: scores["impact"],
        CONFIDENCE: scores["confidence"],
        SIZE: scores["size"],
        TARGET_REPO: idea["target_repo"],
    }
    return {field: value for field, value in have.items() if value is not None}


def _enter(ctx, item, source, parent):
    ctx.move(item, STATE.INBOX, f"filed from {source}" + (f", under {parent}" if parent else ""))


def file_dump(ctx, title, text, source):
    """File raw text as a Dump and return its full name. It gets no Status: a Dump is not on the board."""
    text = _dump_text({"title": title, "text": text})
    ctx.need_issue_fields([SOURCE_FIELD])
    dump = _open(ctx, JOB.DUMP, text)
    item = _name("dump", dump)
    with _half_done(item, dump):
        ctx.write_fields(item, {SOURCE_FIELD: source})
    return item


def file_idea(ctx, idea, source, parent=None):
    """File one Idea into Inbox and return its full name. For code only: a session writes a drop file instead.
    Each call opens an issue. A stage that may be killed and called again uses a drop file (contracts.drop), which is filed once."""
    ctx.onto.source(source)
    idea = contracts.validate("idea", idea)
    if source != SOURCE.YOU:
        idea["scores"] = contracts._scores({}, "scores")  # only the owner's scores count
    return (ctx.filing.file_idea if ctx.filing else _file_idea)(ctx, idea, source, parent)


def _file_idea(ctx, idea, source, parent):
    text = _idea_text(idea)
    number = _check_room(ctx, parent, 1, {}) if parent else None
    fields = _fields(idea, source)
    ctx.need_issue_fields(fields)
    issue = _open(ctx, JOB.IDEA, text)
    item = _name("idea", issue)
    with _half_done(item, issue):
        if parent:
            hierarchy.add_sub_issue(ctx.core, ctx.issue(parent)[0], number, issue["id"])
        ctx.write_fields(item, fields)
        _enter(ctx, item, source, parent)
    return item


# ---- a drop file ----


def _marks(name, data):
    """{mark: place} of everything in a drop file; place 0 is the Dump."""
    return {_mark(name, place): place for place in range(len(data["ideas"]) + 1)}


def _place(marks, issue):
    """The place in the file this issue was opened for, or None. The mark is the last line of its body."""
    return marks.get((issue["body"] or "").rstrip().rpartition("\n")[2])


def verdict_comment(name, data):
    """The comment that a rethink file leaves on its item."""
    if data["verdict"] == SHAPE:
        head = f"**Rethought with the owner: it goes on.** The text of this issue is new, and the factory makes a ticket of it next. {contracts.NOTHING}"
    else:
        head = f"**Rethought with the owner: it is given up.** This issue is closed. {contracts.NOTHING}"
    return f"{_mark(name, 0)}\n{head}\n\nWhy: {contracts.quiet(data['why'].strip())}"


def check_drop(name, data):
    """The clean copy of a drop file's contents. ContractError: it can never be used. Its parent is checked by read_drop."""
    data = contracts.validate("drop-file", data)
    if data["kind"] == RETHINK:
        _check_length("the body", data["body"] or "", MAX_BODY)
        _check_length("the why", verdict_comment(name, data), MAX_BODY)
        return data
    if data["dump"]:
        _dump_text(data["dump"], _mark(name, 0))
    for place, idea in enumerate(data["ideas"], 1):
        _idea_text(idea, _mark(name, place))
    if not data["parent"] and len(data["ideas"]) > MAX_CHILDREN:
        raise ContractError(f"{len(data['ideas'])} Ideas: GitHub takes {MAX_CHILDREN} under one Dump")
    return data


def read_drop(ctx, path, kind):
    """The checked contents of a drop file, or None when it is of another kind or for another org. ContractError: it can never be used. Any other
    error: try again later."""
    text = path.read_bytes()
    try:
        data = check_drop(path.stem, json.loads(text.decode("utf-8")))
    except ContractError:
        raise
    except (ValueError, RecursionError) as e:
        raise ContractError(f"not JSON that can be read: {type(e).__name__}: {e}") from None
    if data["kind"] != kind or (data["org"] or ctx.org).lower() != ctx.org.lower():
        return None
    if data["parent"]:
        _check_room(ctx, data["parent"], len(data["ideas"]), _marks(path.stem, data))
    return data


def _own_marked(ctx, marks, rows):
    """Those of these issues that the factory opened with one of `marks`. In anybody else's, a mark is only text."""
    return ctx.core.opened([i for i in rows if _place(marks, i) is not None])


def _filed(ctx, marks, since):
    """{place: issue} of what an earlier, cut-short call opened: the factory's issues that carry one of `marks`."""
    found, page = {}, 1
    while True:
        query = f"state=all&since={since:%Y-%m-%dT%H:%M:%SZ}&per_page={hierarchy.PER_PAGE}&page={page}"
        rows = ctx.core.rest("GET", f"/repos/{ctx.org}/{work_repo()}/issues?{query}")
        found.update({_place(marks, i): i for i in _own_marked(ctx, marks, rows)})
        if len(rows) < hierarchy.PER_PAGE:
            return found
        page += 1


def file_drop(ctx, name, data, written_at):
    """File a checked drop file; what is on GitHub already is not filed again. `written_at`: when the file was written, so only
    issues changed since then are looked at (a day of margin, for clocks that differ)."""
    have = _filed(ctx, _marks(name, data), written_at - timedelta(days=1))
    source, parent = data["source"], data["parent"]
    if data["dump"]:
        dump = have.get(0) or _open(ctx, JOB.DUMP, _dump_text(data["dump"], _mark(name, 0)))
        parent = _name("dump", dump)
        ctx.write_fields(parent, {SOURCE_FIELD: source})
    repo, number = ctx.issue(parent)
    linked = {child["id"] for child in hierarchy.sub_issues(ctx.core, repo, number)}
    waiting = []
    for place, idea in enumerate(data["ideas"], 1):
        issue = have.get(place) or _open(ctx, JOB.IDEA, _idea_text(idea, _mark(name, place)))
        if issue["id"] not in linked:
            hierarchy.add_sub_issue(ctx.core, repo, number, issue["id"])
        item = _name("idea", issue)
        if ctx.gh.get_fields(item).get(status.CODE_STATUS) is None:
            status.revert(item, "its move to Inbox was cut short")  # Status without the marker; does nothing when there is no Status
            ctx.write_fields(item, _fields(idea, source))
            waiting.append(item)
    for item in waiting:
        _enter(ctx, item, source, parent)
