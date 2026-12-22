"""Shaping stage: an Idea becomes a Ready ticket.

  on_tick   closes a split parent whose children are done; claims waiting items, highest Value first, `workers` at a time
  run       for a claimed item: starts the shaper session, takes its result, writes it to the issue, runs the Ready gate

One claim is one try. A try fails when the gate refuses the ticket, or the session timed out, was lost or gave no valid result.
The first failure since the item came into Shaping gets one more try, the second goes to Rethink. Why a try failed is in its claim's
`outcome`, which the next session reads. A Claude limit or outage is not a try: the item waits in Shaping.

A split: the same session shapes the children. Code files each one as a sub-issue and runs the gate on it; one the gate refuses
stays in Shaping and is shaped again by itself. The parent waits in Ready, blocked by its children (the "split" note).
Killed between two writes, the next tick goes on from the session's result. The one gap: killed after a child's issue is made and
before it is linked to the parent, that issue stays behind, on no board, and a second one is made.
"""

from pathlib import Path

from lib.v1 import gate, ontology, status
from lib.v1.contracts import (
    CONFIDENCE,
    IDEA_INVALID,
    IMPACT,
    JOB,
    LIMIT,
    PRIORITY,
    SHAPER_PRIORITIES,
    SIZE,
    SIZES,
    SOURCE_FIELD,
    STATE,
    TARGET_REPO,
    USAGE_LIMIT,
    VALUE,
    WORKER,
    add_note,
    end,
    is_split_parent,
    iso,
    key,
    limited_until,
    notes,
    parse_note,
    read_claim,
    take_claim,
    update_claim,
    when,
)
from lib.v1.gh import hierarchy, issues
from lib.v1.runner import poll_session, session_dir, session_of, start_session, stop_session

handles = [STATE.SHAPING]

ROLE = "shaper"
PROMPT = Path(__file__).resolve().parents[3] / "agents" / "v1" / "shaper.md"  # lint: ok the repo's root
AT_WORK, GATE_ONLY = "being shaped", "at the Ready gate"  # claim steps
NOT_A_TRY = (USAGE_LIMIT, "needs-login", "api-error")  # nothing is wrong with the item
TITLE_MAX = 256  # lint: ok GitHub's limit


def on_tick(ctx):
    _close_split_parents(ctx)
    _claim_waiting(ctx)


def run(ctx, item):
    claim = read_claim(ctx, item)[1]
    if claim is None or claim["outcome"] or not _ours(ctx, claim):
        return  # waiting for its turn, or another machine's
    workdir = session_dir(ctx, claim["run_id"], ROLE, 0)
    handle = session_of(claim, workdir)
    if handle is None:
        if claim["step"] == GATE_ONLY or is_split_parent(ctx, item):  # shaped already
            _gate(ctx, item, "passed the Ready gate")
        elif not limited_until(ctx):
            update_claim(ctx, item, session=start_session(ctx, ROLE, PROMPT.read_text(encoding="utf-8"), workdir, _inputs(ctx, item)))
        return
    got = poll_session(ctx, handle)
    if got is None:
        limit = ctx.cfg["limits_seconds"][LIMIT.SHAPING]
        if (ctx.now() - when(handle["started_at"])).total_seconds() > limit:
            stop_session(ctx, handle)
            _failed(ctx, item, f"no result after {limit} seconds", error="timeout")
    elif got.error in NOT_A_TRY:
        end(ctx, item, f"waiting, {got.error}: {got.why}", error=got.error, retry_at=got.retry_at)
    elif not got.ok:
        _failed(ctx, item, f"{got.error}: {got.why}", error=got.error, **got.usage)
    elif got.verdict == IDEA_INVALID:
        why = f"{IDEA_INVALID}: {got.result['summary']}"
        end(ctx, item, why, STATE.RETHINK, why, **got.usage)
    else:
        _apply(ctx, item, got.result, got.usage)


# ---- the queue ----


def _ours(ctx, claim):
    return (claim["worker"], claim["host"]) == (ctx.worker, ctx.host)


def _held(ctx, card):
    """Does somebody work on it? Another machine's claim counts until its lease runs out."""
    if not card.fields.get(WORKER):
        return False
    claim = read_claim(ctx, card.name)[1]
    return bool(claim) and not claim["outcome"] and (_ours(ctx, claim) or when(claim["lease_until"]) > ctx.now())


def _claim_waiting(ctx):
    waiting, free = [], ctx.cfg["workers"]
    for card in ctx.board():
        if card.status == STATE.SHAPING and not card.human_moved:
            if _held(ctx, card):
                free -= 1
            else:
                waiting.append(card.name)
    if free <= 0 or not waiting or limited_until(ctx):
        return
    value = {item: ctx.fields(item).get(VALUE) or 0 for item in waiting}
    for item in sorted(waiting, key=lambda i: (-value[i], key(i)[1])):
        if free > 0 and take_claim(ctx, item, AT_WORK):  # None: it waits after a Claude limit, or another loop was first
            free -= 1


# ---- one try ----


def _failures(ctx, item):
    """The outcomes of the failed tries since the item came into Shaping, latest first."""
    found = []
    for _, claim in reversed(notes(ctx, item, "claim")):
        ending = claim["ending"] or {"from": STATE.SHAPING, "to": None}  # none: its lease ran out
        if ending["from"] != STATE.SHAPING or ending["to"] not in (None, STATE.SHAPING):
            break  # triage's claim, or the one that took it out of Shaping before
        if ending["to"] or (claim["error"] and claim["error"] not in NOT_A_TRY):
            found.append(claim["outcome"])
    return found


def _failed(ctx, item, why, error=None, via=None, **usage):
    """One more try, or Rethink when this was the second failure."""
    if _failures(ctx, item):
        end(ctx, item, f"failed twice, {why}", STATE.RETHINK, f"shaping failed twice: {why}", via=via, **usage)
    elif via:
        end(ctx, item, why, STATE.SHAPING, why, via=via, **usage)
    else:
        ctx.event(item, error, why, **usage)  # no Status change, so the session's cost is recorded here
        end(ctx, item, why, error=error, retry_at=iso(ctx.now()))


def _gate(ctx, item, passed, found=None, **usage):
    """Through the Ready gate: Ready, or a failed try. `found`: problems known already."""
    found = found or gate.problems(ctx, item)
    if found:
        _failed(ctx, item, f"the Ready gate refused it: {'; '.join(found)}", via=gate.STEP, **usage)
    else:
        end(ctx, item, passed, STATE.READY, passed, via=gate.STEP, **usage)


def _inputs(ctx, item):
    """What the session gets: files beside it, and a clone of the target repo to read."""
    repo, number = ctx.issue(item)
    issue, fields = issues.get(ctx.core, repo, number), ctx.fields(item)
    text = f"# {issue['title']}\n\n{gate.original(issue['body']) or 'No text.'}\n"
    said = [c["body"] for c in issues.comments(ctx.core, repo, number) if not parse_note(c["body"])]
    if said:
        text += "\n# Comments on it\n\n" + "\n\n---\n\n".join(said) + "\n"
    files = {"idea.md": text, "shapes.md": _shapes(ctx), "related.md": _related(ctx, issue, repo)}
    failures = _failures(ctx, item)
    if failures:
        files["last-try.md"] = f"{failures[0]}\n\nThe issue as that try left it:\n\n# {issue['title']}\n\n{issue['body'] or 'No text.'}\n"
    return {"files": files, "repo": _target(ctx, fields.get(TARGET_REPO)), "seconds": ctx.cfg["limits_seconds"][LIMIT.SHAPING]}


def _target(ctx, repo):
    """The enabled repo an item is for: the one it names, or the only one there is."""
    enabled = ctx.cfg["enabled_repos"]
    return repo if repo in enabled else enabled[0] if not repo and len(enabled) == 1 else None


def _shapes(ctx):
    """The job types and the words a ticket may use, from the ontology and the config."""
    out = [
        f"Priorities: {', '.join(SHAPER_PRIORITIES)}. Sizes: {', '.join(SIZES)}.",
        f"Ways to verify a Done-when line: {', '.join(gate.VERIFY)}.",
        f"Target repos: {', '.join(ctx.cfg['enabled_repos'])}.",
    ]
    for name in ctx.cfg["job_types"]:
        job = ctx.onto.jobtypes[name]
        wanted = ", ".join(s for s in job["required-sections"] if s != gate.DONE_WHEN)
        out.append(
            f"## {name}\n\n{job['meaning']}\n\n- Sections: {wanted}\n- Steps of the work: {', '.join(job['steps'])}\n"
            f"- Done means: {job['done']}\n- The checker asks: {', '.join(job['checker-criteria'])}"
        )
    return "\n\n".join(out) + "\n"


def _words(issue):
    return {w for w in f"{issue['title']} {issue['body'] or ''}".lower().split() if len(w) > 2}


def _related(ctx, me, repo):
    """Every open ticket and Idea, the nearest first (by shared words), one line each."""
    mine = _words(me)
    dump = ctx.onto.jobtypes[JOB.DUMP]["github-type"]
    rows = []
    for i in hierarchy.paged(ctx.core, f"/repos/{repo}/issues"):  # GitHub lists the open ones
        kind = (i.get("type") or {}).get("name")
        if i["number"] != me["number"] and kind != dump and "pull_request" not in i:
            words = _words(i)
            near = len(mine & words) / (len(mine | words) or 1)
            rows.append((-near, i["number"], f"- #{i['number']} ({kind}) {i['title']}: {' '.join(gate.original(i['body']).split())[:200]}"))
    return "\n".join(line for *_, line in sorted(rows)) or "No other open items."


# ---- the result ----


def _apply(ctx, item, result, usage):
    ticket, children = result["ticket"], result["children"]
    found = _plan_problems(ctx, item, [ticket, *children])
    if not found:
        repo, number = ctx.issue(item)
        body = gate.render(ctx.onto, ticket, gate.original(issues.get(ctx.core, repo, number)["body"]))
        change = {"title": ticket["title"], "body": body, "type": ctx.onto.jobtypes[ticket["job_type"]]["github-type"]}
        ctx.core.rest("PATCH", f"/repos/{repo}/issues/{number}", change)  # one write, so the issue is never half a ticket
        _write_fields(ctx, item, ticket, ctx.fields(item))
        found = gate.problems(ctx, item)
    if found:  # a parent that is refused files no children
        _gate(ctx, item, "", found, **usage)
        return
    blockers = [issues.get(ctx.core, repo, n)["id"] for n in ticket["blocked_by"]]
    passed = "passed the Ready gate"
    if children:
        made = _file_children(ctx, item, children)
        blockers += [i["id"] for i in made]
        listed = ", ".join(f"#{i['number']}" for i in made)
        passed = f"split into {listed}"
        if not is_split_parent(ctx, item):
            text = f"Split into {listed}. This ticket is never built itself; it closes when they are done."
            add_note(ctx, item, "split", {"children": [i["number"] for i in made]}, text)
    _wait_for(ctx, item, blockers)
    _gate(ctx, item, passed, **usage)


def _plan_problems(ctx, item, tickets):
    """What would stop the writes half-way, checked for the ticket and its children before the first one."""
    found = [f"the title is longer than {TITLE_MAX} characters: {t['title']}" for t in tickets if len(t["title"]) > TITLE_MAX]
    titles = [t["title"] for t in tickets]
    found += [f"two tickets have the title '{t}'" for t in dict.fromkeys(titles) if titles.count(t) > 1]
    return found + gate.link_problems(ctx, item, list(dict.fromkeys(n for t in tickets for n in t["blocked_by"])))


def _write_fields(ctx, item, ticket, have):
    """Priority stays when it is set: the owner may have set it. Size was triage's guess; shaping decides it."""
    repo = ticket["target_repo"] or _target(ctx, have.get(TARGET_REPO)) or have.get(TARGET_REPO)
    ctx.write_fields(item, {PRIORITY: have.get(PRIORITY) or ticket["priority"], SIZE: ticket["size"], TARGET_REPO: repo})


def _wait_for(ctx, item, ids):
    """Native blocked-by links to these issues (database ids)."""
    repo, number = ctx.issue(item)
    have = {i["id"] for i in hierarchy.blocked_by(ctx.core, repo, number)}
    for i in dict.fromkeys(ids):
        if i not in have:
            hierarchy.add_blocked_by(ctx.core, repo, number, i)


def _file_children(ctx, parent, tickets):
    """The children's issues, in order. One this parent has already, by its title, is not made again."""
    repo, number = ctx.issue(parent)
    have = {i["title"]: i for i in hierarchy.sub_issues(ctx.core, repo, number)}
    scores = {f: v for f, v in ctx.fields(parent).items() if f in (SOURCE_FIELD, IMPACT, CONFIDENCE, VALUE)}
    made = []
    for t in tickets:
        issue = have.get(t["title"])
        if issue is None:
            kind = ctx.onto.jobtypes[t["job_type"]]["github-type"]
            issue = issues.create(ctx.core, repo, t["title"], gate.render(ctx.onto, t), kind)
            hierarchy.add_sub_issue(ctx.core, repo, number, issue["id"])
        made.append(issue)
        child = ontology.full_name(key(parent)[0], "ticket", issue["number"])
        if ctx.fields(child).get(status.STATUS):
            continue  # filed before a kill; from here on it is an item of its own
        ctx.write_fields(child, scores)
        _write_fields(ctx, child, t, {TARGET_REPO: ctx.fields(parent).get(TARGET_REPO)})
        _wait_for(ctx, child, [made[n]["id"] for n in t["after"]] + [issues.get(ctx.core, repo, n)["id"] for n in t["blocked_by"]])
        take_claim(ctx, child, GATE_ONLY)
        ctx.move(child, STATE.SHAPING, f"split from #{number}")
        _gate(ctx, child, "passed the Ready gate")
    return made


# ---- split parents ----


def _close_split_parents(ctx):
    """A split parent closes as Done when every child is. A child closed any other way leaves it in Ready, for the owner."""
    for card in list(ctx.board()):
        if card.status != STATE.READY or card.human_moved:
            continue
        repo, number = ctx.issue(card.name)
        split = notes(ctx, card.name, "split")
        if split and all(issues.get(ctx.core, repo, n)["state_reason"] == "completed" for n in split[-1][1]["children"]):
            issues.close(ctx.core, repo, number, "completed")
            ctx.move(card.name, STATE.DONE, "all its children are done")
