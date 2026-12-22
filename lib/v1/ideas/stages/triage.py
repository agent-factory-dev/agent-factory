"""Triage stage: every Inbox Idea gets one look by a small model, then code scores and routes it (rules: lib/v1/ideas/triage.py).

Inbox    a triager session judges the near items and scores the Idea. Duplicate or nitpick -> Merged; else by Value -> Shaping,
         Backlog or Parked. No valid answer twice: it stays in Inbox with an event, until a person moves it.
         An agent's own Idea stops at Backlog. The owner's is not merged as a duplicate: it gets a link and goes on.
Backlog  Value is worked out again from the scores; when it changed, the item is routed again.
Parked   the same, up to Backlog; untouched for the limit: closed as not planned, Dropped.
A card a person moved stays where they put it until a score changes: only a changed Value moves an item.
A score that is there before triage was set by the owner. The `scores` note on the issue holds what triage wrote; a field that
differs from it was changed by the owner since, and is left alone from then on.
With `refinement: off` in the site config nothing here runs: items stay where they are, and a session's answer waits.
"""

import json
import re
from pathlib import Path

from lib.v1.control import config
from lib.v1.control.contracts import (  # fmt: skip
    CLAUDE_DOWN,
    CONFIDENCE,
    COVERED_BY,
    NOTHING,
    SOURCE,
    SOURCE_FIELD,
    STATE,
    TARGET_REPO,
    USAGE_LIMIT,
    VALUE,
    WORKER,
    BoardItem,
    ContractError,
    add_note,
    end,
    key,
    limited_until,
    notes,
    quiet,
    read_claim,
    session_failed,
    take_claim,
    timers,
    update_claim,
    validate,
    when,
)
from lib.v1.delivery.runner import poll_session, session_dir, session_of, start_session, stop_session
from lib.v1.github import fields as gh_fields
from lib.v1.github import issues
from lib.v1.ideas import triage as rules
from lib.v1.ideas.filing import file_idea

handles = list(rules.WAITING)

TRIES = "triage-tries"  # in the claim's counts: sessions that gave no usable answer
WAIT = (USAGE_LIMIT, CLAUDE_DOWN, "needs-login", "api-error")  # not the item's fault: no try is used up
INTO = re.compile(r"(?:Duplicate of|Folded into) .*#(\d+)")  # the last number: where it went in the end
MERGED_INTO = re.compile(r"(?:Duplicate of|Folded into) #(\d+)")

_read = {}  # the issues as this tick read them: {"ctx": ctx, "items": {number: Item}}


def run(ctx, item):
    if not config.refinement_on(ctx.cfg):
        return
    if not ctx.cfg["triage"]:
        raise ContractError("the site config has no `triage` group; copy it from templates/v1/site-config.yaml")
    card = next(c for c in ctx.board() if key(c.name) == key(item))
    me = _items(ctx, item).get(key(item)[1])
    if me is None:
        return  # deleted or moved to another repo since the board was read
    if card.status == STATE.INBOX:
        _inbox(ctx, item, me)
    elif not me.closed:
        _rescore(ctx, item, me)


def on_tick(ctx):
    """Keep the Value of the Shaping queue right (the highest goes first): its scores may change there too, and a kill between a
    move and its Value leaves the old one."""
    queue = [c for c in ctx.board() if c.status == STATE.SHAPING and not c.fields.get(WORKER) and not c.human_moved]
    for card in queue if ctx.cfg["triage"] and config.refinement_on(ctx.cfg) else ():
        me = _items(ctx, card.name).get(key(card.name)[1])
        v = me and _value(ctx, me)
        if v is not None and v != me.fields.get(VALUE):
            ctx.write_fields(card.name, {VALUE: v})
    _read.clear()  # other hooks may move items before `run`


def _value(ctx, me):
    return rules.chores_value(me.text) if rules.chores_repo(me) else rules.value(ctx.cfg, me.scores)


# ---- reading ----


def _items(ctx, item):
    """{number: Item} of the work repo's issues that are on the board, read once per tick. Also a Chores ticket that is not on it:
    `_fold` was killed while it was being filed."""
    if _read.get("ctx") is not ctx:
        known = ctx.issue_field_defs().values()
        cards = {key(c.name): c for c in ctx.board()}
        found = {}
        for row in issues.list_all(ctx.core, ctx.issue(item)[0]):
            card = cards.get((key(item)[0], row["number"])) or BoardItem(f"{key(item)[0]}.idea.{row['number']}", {})
            me = _item(row, card, gh_fields.by_name(row.get("issue_field_values"), known))
            if me.status or rules.chores_repo(me):
                found[me.number] = me
        _read.update(ctx=ctx, items=found)
    return _read["items"]


def _item(row, card, values):
    return rules.Item(
        number=row["number"],
        title=row["title"],
        text=row["body"] or "",
        name=card.name,
        status=card.status,
        repo=card.fields.get(TARGET_REPO),
        worker=card.fields.get(WORKER),
        source=values.get(SOURCE_FIELD),
        fields=values,
        updated=row["updated_at"],
        closed=row["closed_at"],
        closed_as=row["state_reason"],
    )


# ---- Inbox ----


def _inbox(ctx, item, me):
    claim = read_claim(ctx, item)[1]
    held = claim is not None and not claim["outcome"]
    if me.closed:  # by a person, or by `_close` before a kill. As not planned: control/stages/moves.py has dropped it already
        why, to = f"a person closed it as {me.closed_as.replace('_', ' ')}", STATE.MERGED if me.closed_as == "duplicate" else None
        if to and (by := _followed(ctx, item)):
            why = f"{COVERED_BY}#{by}"
        if held:
            _let_go(ctx, item, why, to)
        elif to:
            ctx.move(item, to, why)
        return
    if rules.chores_repo(me):
        v = rules.chores_value(me.text)
        ctx.write_fields(item, {VALUE: v})
        ctx.move(item, rules.route(ctx.cfg, v, me.source), f"Chores ticket, {rules.explain(ctx.cfg, v, me.source)}")
        return
    tries = claim["counts"].get(TRIES, 0) if claim else 0
    if tries > 1:
        if held:
            _give_up(ctx, item, claim["error"] or "no usable answer")
        return
    mine = held and (claim["worker"], claim["host"]) == (ctx.worker, ctx.host)
    handle = session_of(claim, session_dir(ctx, claim["run_id"], rules.ROLE, tries)) if mine else None
    if handle is None:
        handle = _start(ctx, item, me, claim if mine else None, tries)
    got = poll_session(ctx, handle) if handle else None
    if got is None:
        return
    if got.ok:
        _apply(ctx, item, me, got.result, json.loads(_shown_file(Path(handle["workdir"])).read_text(encoding="utf-8")), got.usage)
    elif got.error in WAIT:
        end(ctx, item, session_failed(got.error, got.why), error=got.error, retry_at=got.retry_at)
    else:
        claim = read_claim(ctx, item)[1]
        update_claim(ctx, item, session=None, error=got.error, counts={**claim["counts"], TRIES: tries + 1})
        if tries:
            _give_up(ctx, item, f"{got.error}: {got.why}", **got.usage)
        else:
            ctx.event(item, "triage-retry", f"{got.error}: {got.why}", **got.usage)


def _followed(ctx, item):
    """The number `_close` named before a kill, or None: a person closed it."""
    said = [INTO.match(c["body"]) for c in issues.comments(ctx.core, *ctx.issue(item))]
    return next((m[1] for m in said if m), None)


def _start(ctx, item, me, claim, tries):
    """The new session's handle, or None: not now."""
    if limited_until(ctx):
        return None
    if claim is None:
        busy = [c for c in ctx.board() if c.status == STATE.INBOX and c.fields.get(WORKER) and c.name != item]
        if len(busy) >= ctx.cfg["triage"]["at_once"]:
            return None
        claim = take_claim(ctx, item, "triage")
        if claim is None:
            return None
    near = rules.near(ctx.cfg, me, _items(ctx, item), ctx.now())
    workdir = session_dir(ctx, claim["run_id"], rules.ROLE, tries)
    _keep_shown(workdir, [i.number for i in near])
    inputs = {"seconds": ctx.cfg["triage"]["session_seconds"]}
    handle = start_session(ctx, rules.ROLE, rules.prompt(me, near), workdir, inputs)
    update_claim(ctx, item, session=handle)
    return handle


def _shown_file(workdir):
    return workdir.with_name(f"{workdir.name}.shown.json")


def _keep_shown(workdir, numbers):
    """Which items the session is asked about: its judgement counts for these only. The first list stays: after a kill, `start_session`
    finds the session that got it."""
    path = _shown_file(workdir)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(numbers), encoding="utf-8")
        tmp.replace(path)


def _give_up(ctx, item, why, **usage):
    ctx.event(item, "triage-failed", f"stays in {STATE.INBOX}, twice no usable answer: {why}", **usage)
    end(
        ctx,
        item,
        f"it could not score this idea, in two tries. To have it built without a score, drag it to {STATE.BACKLOG} on the board, and then to {STATE.SHAPING}",
    )


def _apply(ctx, item, me, result, shown, usage):
    me.fields = ctx.fields(item)  # the owner may have set a score while the session ran
    found = notes(ctx, item, "scores")
    note = found[-1][1] if found else validate("scores", {})
    gained = len(note["duplicates"])
    scored = {k: note[k] for k in rules.SCORES if note[k] is not None}
    if scored:  # by an earlier try that was killed: the note holds what was decided
        result, gained = {**result, **scored}, 0
    items = _items(ctx, item)
    _follow(ctx, items, [m["number"] for m in result["matches"] if m["judgement"] == "duplicate" and m["number"] in shown])
    d = rules.decide(ctx.cfg, me, result, items, shown, gained)
    if d.into:
        _merge(ctx, item, me, d, usage)
        return
    if d.related:
        _say(ctx, item, f"Related: {', '.join(f'#{n}' for n in d.related)}. They look like this one. {NOTHING}")
    ours = {k: v for k, v in d.scores.items() if me.scores[k] is None}
    if ours and not scored:
        text = ", ".join(f"{rules.SCORES[k]} {v}" for k, v in d.scores.items())
        add_note(
            ctx,
            item,
            "scores",
            {**ours, "duplicates": note["duplicates"]},
            f"**The factory scored this idea:** {text}. To change a score, change its field at the side of this issue: yours counts.\n\nWhy: {quiet(result['why'])}\n\n{rules.SCALE}",
        )
    if ours:
        ctx.write_fields(item, {rules.SCORES[k]: v for k, v in ours.items()})
    if d.nitpick:
        _fold(ctx, item, me, d, usage)
    else:
        end(ctx, item, "triaged", d.to, d.why, fields={VALUE: d.value}, **usage)
        _read.clear()


# ---- Merged ----


def _follow(ctx, items, numbers):
    """Fill in where merged items went, from the comment `_merge` or a person left on them."""
    for n in numbers:
        while n in items and items[n].status == STATE.MERGED and items[n].into is None:
            said = [MERGED_INTO.match(c["body"]) for c in issues.comments(ctx.core, *ctx.issue(items[n].name))]
            into = [int(m[1]) for m in said if m]
            if not into:
                break
            items[n].into = n = into[-1]


def _merge(ctx, item, me, d, usage):
    """`me` says the same as `d.twin`: the survivor `d.into` gains Confidence, unless it is a Chores ticket or was dropped."""
    text = f"Duplicate of #{d.twin.number}"
    if d.into is not d.twin:
        text += f", which is covered by #{d.into.number}"
    if d.into.status != STATE.DROPPED and not rules.chores_repo(d.into):
        _gain(ctx, d.into, me)
    _close(ctx, item, f"{text}. This one is closed: follow #{d.into.number} instead.", d.into.number, d.why, usage)


def _gain(ctx, survivor, me):
    """One step more Confidence for the survivor, once per duplicate, unless the owner set it. Its own next turn routes it again."""
    have = ctx.fields(survivor.name)
    found = [n for _, n in notes(ctx, survivor.name, "scores")]
    note = found[-1] if found else validate("scores", {})
    if me.number not in note["duplicates"]:
        ours = note["confidence"] is not None and have.get(CONFIDENCE) == note["confidence"]
        note = {**note, "confidence": rules.more(note["confidence"]) if ours else None, "duplicates": [*note["duplicates"], me.number]}
        add_note(
            ctx, survivor.name, "scores", note, f"#{me.number} asks for the same, so it was closed as a duplicate of this one. {NOTHING}"
        )
    if note["confidence"] in (None, have.get(CONFIDENCE)) or have.get(CONFIDENCE) not in [n["confidence"] for n in found]:
        return
    ctx.write_fields(survivor.name, {CONFIDENCE: note["confidence"]})


def _fold(ctx, item, me, d, usage):
    """One line in the repo's Chores ticket, which is filed when there is none that takes it."""
    title, line = rules.chores_title(me.repo), rules.chores_line(me, d.value)
    tickets = (i for i in _items(ctx, item).values() if rules.chores_repo(i) == me.repo and rules.takes_lines(i, me))
    ticket = next(tickets, None)
    if ticket:
        name = ticket.name
        if ticket.status is None:
            ctx.write_fields(name, {SOURCE_FIELD: me.source or SOURCE.YOU, TARGET_REPO: me.repo})
            ctx.move(name, STATE.INBOX, "its filing was cut short")
            ctx.forget_board()
    else:
        why = "Small jobs, not worth a ticket each, so they are done together. Value says how much a job is worth doing. This ticket's Value is that of all the jobs not ticked yet, added up."
        idea = {"title": title, "what": line, "why": why, "target_repo": me.repo}
        name = file_idea(ctx, idea, me.source or SOURCE.YOU)
        ctx.forget_board()  # the new ticket is on it now
    repo, number = ctx.issue(name)
    body = issues.get(ctx.core, repo, number)["body"] or ""
    if not rules.has_line(body, me.number):
        issues.edit_body(ctx.core, repo, number, rules.add_line(body, line))
    _close(
        ctx,
        item,
        f"Folded into #{number}, a list of small jobs for {me.repo}. This one is closed: follow #{number} instead.",
        number,
        d.why,
        usage,
    )


def _close(ctx, item, text, into, why, usage):
    _say(ctx, item, text)
    issues.close(ctx.core, *ctx.issue(item), "duplicate")
    end(ctx, item, f"{COVERED_BY}#{into}", STATE.MERGED, why, **usage)
    _read.clear()


def _say(ctx, item, text):
    """A comment, unless it is there already (a kill after it)."""
    if text not in [c["body"] for c in issues.comments(ctx.core, *ctx.issue(item))]:
        issues.comment(ctx.core, *ctx.issue(item), text)


# ---- Backlog and Parked ----


def _let_go(ctx, item, why, to=None):
    claim = read_claim(ctx, item)[1]
    if claim and not claim["outcome"]:
        if claim["session"]:
            stop_session(ctx, claim["session"])
        end(ctx, item, why, to, why)


def _rescore(ctx, item, me):
    v = _value(ctx, me)
    old = me.fields.get(VALUE)
    if v is not None and v != old:
        to = rules.route(ctx.cfg, v, me.source)
        if old is None or to == me.status:  # no Value yet: a person put it here before triage
            ctx.write_fields(item, {VALUE: v})
            return
        why = f"{rules.explain(ctx.cfg, v, me.source)}, was {old:g}"
        _read.clear()  # the next item of this tick must not be compared with the old picture
        if me.status == STATE.PARKED and to == STATE.SHAPING:  # by way of Backlog, whose turn sees the old Value and goes on
            ctx.move(item, STATE.BACKLOG, why)
            return
        ctx.move(item, to, why)
        ctx.write_fields(item, {VALUE: v})
        return
    for row, seconds in timers(ctx, me.status):
        touched = max(ctx.entered(item, me.status), when(me.updated))
        if (ctx.now() - touched).total_seconds() >= seconds:
            _read.clear()
            issues.close(ctx.core, *ctx.issue(item), "not_planned")
            ctx.move(item, row["to"], f"untouched for {seconds // 86400} days")  # lint: ok seconds in a day
