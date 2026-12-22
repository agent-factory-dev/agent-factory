"""The daily Discord digest: done yesterday, in flight, blocked, stuck, Claude usage and, on the configured weekday, the Parked list.

lib/v1/stages/alerts.py decides when it is sent. What was done and used comes from the event log (lib/v1/telemetry.py), what is
going on now from the board. It is one message, so a long list is cut short and says how many more there are.
"""

from bot.core import escape
from lib.v1 import telemetry
from lib.v1.contracts import BLOCK_REASON, STATE, limited_until, parse_ref
from lib.v1.gh import issues
from lib.v1.gh.core import GHError

MAX = 2000  # lint: ok Discord's limit for one message
SHOWN = 20  # lint: ok more lines of one list would not fit; each may cost a read from GitHub
TITLE = 80  # lint: ok characters of a title
IN_FLIGHT = (*telemetry.WORKING, STATE.YOUR_MERGE)


def link(ctx, item, url=None):
    """The item's title as a link, to the issue unless `url` says otherwise. Its name when GitHub cannot give the title."""
    repo, number = ctx.issue(item)
    try:
        title = issues.get(ctx.core, repo, number)["title"]
    except GHError:
        title = item
    return f"[{escape(title[:TITLE])}](<{url or f'https://github.com/{repo}/issues/{number}'}>)"


def pr_url(ref):
    repo, number = parse_ref(ref)
    return f"https://github.com/{repo}/pull/{number}"


def text(ctx, start, end, parked):
    """The digest of the day from `start` to `end`. `parked`: with the Parked list."""
    log = telemetry.read()
    day, cards = telemetry.results(log, start, end), ctx.board()
    stays = {c.name: (ctx.now() - ctx.entered(c.name, c.status)).total_seconds() for c in cards if c.status in telemetry.WORKING}
    limit = ctx.cfg["stuck_seconds"]
    lists = [
        (
            f"Done since yesterday {ctx.cfg['digest_time']}",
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
    if parked:
        lists.append((STATE.PARKED, [c for c in cards if c.status == STATE.PARKED], lambda c: link(ctx, c.name)))
    made = [(heading, [line(x) for x in found[:SHOWN]], len(found)) for heading, found, line in lists]
    for shown in range(SHOWN, -1, -1):
        out = "\n".join([f"**Factory digest, {end:%A %d %B}**", *(_list(*m, shown) for m in made), usage(ctx, day)])
        if len(out) <= MAX:
            break
    return out


def _list(heading, lines, total, shown):
    if not total:
        return f"**{heading}:** none"
    rows = [f"**{heading}: {total}**", *(f"- {line}" for line in lines[:shown])]
    left = total - len(lines[:shown])
    return "\n".join([*rows, f"- and {left} more"] if left else rows)


def usage(ctx, day):
    """One line. No dollars: the factory runs on a subscription, so the price Claude Code reports is not what is paid."""
    tokens, seconds = (sum(kind[k] for kind in day["job_types"]) for k in ("tokens", "session_seconds"))
    line = f"**Claude usage:** {tokens:,} tokens, {telemetry.span(seconds)} of sessions, limit reached {day['usage_limits']} times"
    until = limited_until(ctx)
    return f"{line}; at the limit now, until {until.astimezone():%H:%M on %A}" if until else line
