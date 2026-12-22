"""The daily Discord digest: done yesterday, in flight, blocked, stuck, Claude usage and, on the configured weekday, the Parked list
and the metrics of the last 7 days.

lib/v1/stages/alerts.py decides when it is sent. What was done and used comes from the event log (lib/v1/telemetry.py), what is
going on now from the board. It is one message, so a long list is cut short and says how many more there are.
"""

from bot.core import escape
from lib.v1 import telemetry
from lib.v1.contracts import BLOCK_REASON, STATE, claude_down, limited_until, parse_ref
from lib.v1.gh import issues
from lib.v1.gh.core import GHError

MAX = 1900  # lint: ok Discord takes 2000 characters; the rest is for a mention
SHOWN = 20  # lint: ok more lines of one list would not fit; each may cost a read from GitHub
TITLE = 80  # lint: ok characters of a title
IN_FLIGHT = (*telemetry.WORKING, STATE.YOUR_MERGE)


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
    """The digest of the time from `start` to `end`. `weekly`: with the Parked list and the metrics of the last 7 days."""
    log = telemetry.read()
    day, cards = telemetry.results(log, start, end), ctx.board()
    stays = {c.name: ctx.awake_since(ctx.entered(c.name, c.status)).total_seconds() for c in cards if c.status in telemetry.WORKING}
    limit = ctx.cfg["stuck_seconds"]
    lists = [
        (
            f"Done since {start:%A %d %B %H:%M}",
            day["done"],
            lambda d: link(ctx, d["item"], d["pr"] and pr_url(d["pr"])),
        ),
        ("In flight", [c for c in cards if c.status in IN_FLIGHT], lambda c: f"{link(ctx, c.name)}: {c.status}"),
        (
            STATE.BLOCKED,
            [c for c in cards if c.status == STATE.BLOCKED],
            lambda c: f"{link(ctx, c.name)}: {ctx.fields(c.name).get(BLOCK_REASON)}",
        ),
        (
            "Stuck",
            [c for c in cards if limit is not None and stays.get(c.name, 0) >= limit],
            lambda c: f"{link(ctx, c.name)}: {telemetry.span(stays[c.name])} in {c.status}",
        ),
    ]
    if weekly:
        lists.append((STATE.PARKED, [c for c in cards if c.status == STATE.PARKED], lambda c: link(ctx, c.name)))
    made = [(heading, [line(x) for x in found[:SHOWN]], len(found)) for heading, found, line in lists]
    tail = [usage(ctx, day), *(metrics(telemetry.results(log, end - telemetry.WEEK, end)) if weekly else ())]
    cuts = [(SHOWN, n) for n in range(SHOWN, -1, -1)] + [(n, 0) for n in range(SHOWN, -1, -1)]
    for shown, parked in cuts:  # the Parked list is cut first: nothing in it waits for anyone
        out = "\n".join(
            [f"**Factory digest, {end:%A %d %B}**", *(_list(*m, parked if m[0] == STATE.PARKED else shown) for m in made), *tail]
        )
        if len(out) <= MAX:
            break
    return out


def _list(heading, lines, total, shown):
    if not total:
        return f"**{heading}:** none"
    rows = [f"**{heading}: {total}**", *(f"- {line}" for line in lines[:shown])]
    left = total - len(lines[:shown])
    return "\n".join([*rows, f"- and {left} more on the board"] if left else rows)


def usage(ctx, day):
    """One line for the day."""
    tokens, seconds = (sum(kind[k] for kind in day["job_types"]) for k in ("tokens", "session_seconds"))
    line = f"**Claude usage:** {tokens:,} tokens, {telemetry.span(seconds)} of building and checking, limits reached: {day['usage_limits']}"
    if down := claude_down(ctx):
        return f"{line}; Claude is down since {down.since.astimezone():%H:%M on %A}"
    until = limited_until(ctx)
    return f"{line}; at the limit now, until {until.astimezone():%H:%M on %A}" if until else line


def metrics(week):
    """The week's metrics in short; the full tables are on the dashboard and the weekly page."""
    lines = [f"**Last 7 days:** {telemetry.markdown(week).splitlines()[0]}"]
    if week["states"]:
        lines.append("Median time: " + ", ".join(f"{s['state']} {telemetry.span(s['median_seconds'])}" for s in week["states"]))
    if week["job_types"]:
        # the price Claude Code reports; a subscription does not pay it
        kinds = (f"{k['job_type']} {k['done']} done, {k['tokens']:,} tokens, ${k['cost']:.2f} at API prices" for k in week["job_types"])
        lines.append("Per job type: " + "; ".join(kinds))
    return lines
