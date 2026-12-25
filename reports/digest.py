"""The daily Discord digest: done yesterday, in flight, blocked, stuck, the Ready tickets that wait on something nobody works on,
Claude usage and, on the configured weekday, the Ideas only a person can move on, the Parked list and the metrics of the last 7 days.

reports/stages/alerts.py decides when it is sent. What was done and used comes from the event log (reports/telemetry.py), what is
going on now from the board. It is one message, so a long list is cut short and says how many more there are.
"""

from bot.core import escape
from control import config
from control.contracts import (
    BLOCK_REASON,
    CONFIDENCE,
    IMPACT,
    SIZE,
    SOURCE_FIELD,
    STATE,
    VALUE,
    claude_down,
    key,
    limited_until,
    parse_ref,
    reason_words,
    span,
)
from delivery import claim
from github import fields as gh_fields
from github import hierarchy, issues
from github.core import GHError
from ideas import triage
from reports import telemetry

MAX = 1900  # lint: ok Discord takes 2000 characters; the rest is for a mention
SHOWN = 20  # lint: ok more lines of one list would not fit; each may cost a read from GitHub
TITLE = 80  # lint: ok characters of a title
DOING = {  # the state of a ticket that is being worked on, in words
    STATE.TAKEN: "about to be built",
    STATE.BUILDING: "being built",
    STATE.SENT_BACK: "being fixed",
    STATE.CHECKING: "being checked",
    STATE.CI: "being tested",
    STATE.MERGING: "being merged",
    STATE.YOUR_MERGE: "waits for you to merge its pull request",
}
IN_FLIGHT = (*telemetry.WORKING, STATE.YOUR_MERGE)
TO_PICK = f"Ideas that wait for you (to have one built, drag it to {STATE.SHAPING})"
STUCK, HELD_UP = "Taking unusually long", f"{STATE.READY}, but needs another ticket that nobody works on"
NOTES = {  # under a list that shows something
    TO_PICK: f"{triage.SCALE} Value: all three in one number, the highest first.",
    STUCK: "You have nothing to do for these: if one hangs, the factory stops it by itself, then tries again or tells you.",
    HELD_UP: f'To free one: drag what it needs to {STATE.SHAPING}. If that one is closed, {STATE.DROPPED} or {STATE.MERGED}, remove the link "blocked by" on GitHub instead.',
}
LATER = f"Set aside ({STATE.PARKED})"
WHEN = "%A %d %B %H:%M"
NOBODY_WORKS_ON = (STATE.PARKED, STATE.BACKLOG, STATE.DROPPED, STATE.MERGED)


def issue_url(ctx, item):
    return "https://github.com/{}/issues/{}".format(*ctx.issue(item))


def link(ctx, item, url=None):
    """The item's title as a link, to the issue unless `url` says otherwise. Its name when GitHub cannot give the title."""
    try:
        title = issues.get(ctx.core, *ctx.issue(item))["title"]
    except GHError:
        title = item
    return f"[{escape(title[:TITLE])}](<{url or issue_url(ctx, item)}>)"


def pr_url(ref):
    repo, number = parse_ref(ref)
    return f"https://github.com/{repo}/pull/{number}"


def text(ctx, start, end, weekly):
    """The digest of the time from `start` to `end`. `weekly`: with the Ideas to pick, the Parked list and the metrics of the last 7 days."""
    log = telemetry.read()
    day, cards = telemetry.results(log, start, end), ctx.board()
    stays = {c.name: ctx.awake_since(ctx.entered(c.name, c.status)).total_seconds() for c in cards if c.status in telemetry.WORKING}
    limit = ctx.cfg["stuck_seconds"]
    lists = [
        (
            f"Done from {start:{WHEN}} to {end:{WHEN}}",
            day["done"],
            lambda d: link(ctx, d["item"], d["pr"] and pr_url(d["pr"])),
        ),
        (
            "Being worked on now",
            [c for c in cards if c.status in IN_FLIGHT],
            lambda c: f"{link(ctx, c.name)}: {DOING.get(c.status, c.status)}",
        ),
        (
            STATE.BLOCKED,
            [c for c in cards if c.status == STATE.BLOCKED],
            lambda c: f"{link(ctx, c.name)}: {reason_words(ctx.fields(c.name).get(BLOCK_REASON))}",
        ),
        (
            STUCK,
            [c for c in cards if limit is not None and stays.get(c.name, 0) >= limit],
            lambda c: f"{link(ctx, c.name)}: {DOING.get(c.status, c.status)} for {span(stays[c.name])}",
        ),
        (HELD_UP, _held_up(ctx, cards), lambda h: f"{link(ctx, h[0])}: needs {h[1]}"),
    ]
    if weekly and config.refinement_on(ctx.cfg):
        lists.append((TO_PICK, _to_pick(ctx, cards), lambda p: f"{link(ctx, p[0])}: {_scores(p[1])}"))
    if weekly:
        lists.append((LATER, [c for c in cards if c.status == STATE.PARKED], lambda c: link(ctx, c.name)))
    made = [(heading, [line(x) for x in found[:SHOWN]], len(found)) for heading, found, line in lists]
    tail = [usage(ctx, day), *(metrics(telemetry.results(log, end - telemetry.WEEK, end)) if weekly else ())]
    down = range(SHOWN, -1, -1)
    cuts = [(SHOWN, SHOWN, n) for n in down] + [(SHOWN, n, 0) for n in down] + [(n, 0, 0) for n in down]
    for shown, to_pick, parked in cuts:  # the Parked list is cut first, then the Ideas to pick: no work stands still for them
        most = {LATER: parked, TO_PICK: to_pick}
        out = "\n".join([f"**Daily summary, {end:%A %d %B}**", *(_list(*m, most.get(m[0], shown)) for m in made), *tail])
        if len(out) <= MAX:
            break
    return out


def _held_up(ctx, cards):
    """[(item, "#12 (Parked), ...")] of the Ready tickets held by a blocked-by link to something nobody works on: an open item in
    one of those states, or one closed without its work being done. The ticket is not claimed while the link holds (claim.holds).
    A closed one whose card is still on its way to Done is not named."""
    states, found = {issue_url(ctx, c.name): c.status for c in cards}, []
    for c in cards:
        if c.status == STATE.READY:
            named = []
            for b in hierarchy.blocked_by(ctx.core, *ctx.issue(c.name)):
                state, closed = states.get(b["html_url"]), b["state"] != "open"
                if state not in IN_FLIGHT and claim.holds(ctx, c.name, b) if closed else state in NOBODY_WORKS_ON:
                    said = "closed, not done" if closed and state not in (STATE.DROPPED, STATE.MERGED) else state
                    named.append(f"#{b['number']} ({said})")
            if named:
                found.append((c.name, ", ".join(named)))
    return found


def _to_pick(ctx, cards):
    """[(item, its issue fields)] of the Backlog Ideas that triage never sends to Shaping, highest Value first: agents' own, and those
    too big to reach the shape bar."""
    waiting = {key(c.name): c.name for c in cards if c.status == STATE.BACKLOG}
    if not waiting:
        return []
    known, found = ctx.issue_field_defs().values(), []
    for repo in sorted({name for name, _ in waiting}):
        for row in issues.list_all(ctx.core, f"{ctx.org}/{repo}"):  # one read for all of them
            have = gh_fields.by_name(row.get("issue_field_values"), known)
            if (repo, row["number"]) in waiting and (triage.is_agents(have.get(SOURCE_FIELD)) or triage.too_big(ctx.cfg, have.get(SIZE))):
                found.append((waiting[repo, row["number"]], have))
    return sorted(found, key=lambda p: -(p[1].get(VALUE) or 0))


def _scores(have):
    return ", ".join(f"{f} {have[f]}" for f in (VALUE, IMPACT, CONFIDENCE, SIZE) if f in have) or "no scores yet"


def _list(heading, lines, total, shown):
    if not total:
        return f"**{heading}:** none"
    rows = [f"**{heading}: {total}**", *(f"- {line}" for line in lines[:shown])]
    left = total - len(lines[:shown])
    more = [f"- and {left} more on the board"] if left else []
    return "\n".join([*rows, *more, *([NOTES[heading]] if heading in NOTES and lines[:shown] else [])])


def usage(ctx, day):
    """One line for the day."""
    tokens, seconds = (sum(kind[k] for kind in day["job_types"]) for k in ("tokens", "session_seconds"))
    line = f"**Claude:** {span(seconds)} of building and checking in sessions that ended, {tokens:,} tokens. Times the usage limit was reached: {day['usage_limits']}."
    if down := claude_down(ctx):
        return f"{line} Claude has not answered since {down.since.astimezone():%H:%M on %A}; the factory waits for it."
    until = limited_until(ctx)
    return f"{line} It is reached now: nothing new starts until {until.astimezone():%H:%M on %A}." if until else line


def metrics(week):
    """The week's metrics in short; the full tables are on the weekly page and in `factory summary --week`."""
    merged = f", so {week['merge_rate']:.0%} were merged" if week["merge_rate"] is not None else ""
    lines = [f"**Last 7 days:** {len(week['done'])} done, {week['dropped']} given up{merged}."]
    if week["done"]:
        lines.append(f"Last 7 days, fixes needed per ticket, on average: {week['rounds_per_done']:.1f}")
    if states := [s for s in week["states"] if s["state"] != STATE.TAKEN]:  # that one is over in a moment
        lines.append(
            "Last 7 days, usual time per ticket: "
            + ", ".join(f"{DOING.get(s['state'], 'in ' + s['state'])} {span(s['median_seconds'])}" for s in states)
        )
    if week["job_types"]:
        # the price Claude Code reports; a subscription does not pay it
        kinds = (
            f"{'type not known' if k['job_type'] == telemetry.UNKNOWN else k['job_type']}: {k['done']} done, {k['tokens']:,} tokens (a Claude subscription covers this; without one it would cost ${k['cost']:.2f})"
            for k in week["job_types"]
        )
        lines.append("Last 7 days, by type of issue: " + "; ".join(kinds))
    return lines
