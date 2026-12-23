"""Discord, one-way: everything the factory posts by itself. Works no item.

  an item enters Blocked or Rethink   one alert: why, the link, the owner's one step, and its buttons (lib/v1/reports/buttons.py)
  outside-down is cleared by code     "cleared"
  Claude is down, Claude works again  one alert each for the whole outage; the items it blocks and frees get none of their own
  once a day at `digest_time`         the digest (lib/v1/reports/digest.py); on `digest_weekday` with the Ideas to pick, the Parked list and
                                      the week's metrics

It posts as the Discord bot. The digest goes to the site's channel `daily`, all the rest to `needs_you`, the only channel where the
owner is mentioned; their names are in the site config's `discord` (lib/notify.py SiteChannels). The bot's home (bot/README.md) holds the token; without one, an
alert is a line in the loop's log. A post that fails raises, so the event comes again next tick (lib/v1/control/pipeline.py) and none is lost.
"""

import logging
from datetime import date, datetime, time, timedelta

from bot.core import ConfigError, config_path, escape, load_config
from lib import notify
from lib.v1.control.blocks import end_outage
from lib.v1.control.contracts import (
    CLAUDE_DOWN,
    LOGIN,
    NOTHING,
    REASON,
    STATE,
    TOLD_DOWN,
    TOLD_WORKS,
    brief,
    iso,
    notes,
    outage_wait,
    outages,
    owner_step,
    plain,
    read_claim,
    reason_words,
    when,
)
from lib.v1.github.core import GHError
from lib.v1.reports import buttons, digest, telemetry

log = logging.getLogger("factory.alerts")

when_paused = True
DIGEST = "digest"  # the event of a digest that was sent
GO_ON = f"Then press Retry, or drag the ticket to {STATE.READY} on the board. To give the ticket up, press Drop."


def on_event(ctx, event):
    if not telemetry.is_move(event):
        return
    item, to, why, names = event["item"], event["to"], event["why"], ()
    if why.startswith(REASON.OUTSIDE_DOWN) and CLAUDE_DOWN in why:  # contracts.block and blocks.review put it there
        _outages(ctx)
        return
    if to == STATE.BLOCKED:
        reason = why.partition(":")[0]
        ping, names = not ctx.onto.block_reasons.get(reason, {}).get("code-may-clear"), ("retry", "drop")
        text = _alert(ctx, item, to, why, owner_step(reason, GO_ON), reason_words(reason))
    elif to == STATE.RETHINK:
        repo, number = ctx.issue(item)
        step = f"In Claude Code, run `/rethink {repo.split('/')[1]}#{number}` and decide what to do. To give it up, press Drop."
        text, ping, names = _alert(ctx, item, to, why, step, "the factory needs you to think this through again"), True, ("drop",)
    elif (event["from"], to) == (STATE.BLOCKED, STATE.READY) and event["what"] == ctx.onto.move(STATE.BLOCKED, to, "code")["id"]:
        text, ping = (
            f"**Cleared** {digest.link(ctx, item)}\nIt waited for something outside the factory. The factory now tries it again by itself. {NOTHING}",
            False,
        )
    else:
        return
    if notify.bot_ready():
        _post(ctx, "needs_you", text, f"{event['ts']} {item} {event['what']}", ping, buttons.row(ctx.org, names, item) if names else None)
    else:
        log.warning("no Discord bot is set up in %s, so this alert is only here: %s", notify.bot_home(), text)


def _outages(ctx):
    """What there is to say about the last outage, and about an older one that was alerted but whose end could not be sent before the next began."""
    found = outages(ctx)
    for outage in found:
        if outage is found[-1] or TOLD_DOWN in outage.told:
            _outage(ctx, outage)


def _outage(ctx, last):
    """Tell the owner once that Claude is down, and once that it works again; the second also when the first could not be sent."""
    if not last.confirmed:
        return
    if not last.works and TOLD_DOWN not in last.told:
        what, ping = TOLD_DOWN, True
        minutes = outage_wait(ctx) // timedelta(minutes=1)
        text = (
            f"**No answer from Claude** ({ctx.org})\nWhy: {escape(brief(' '.join(last.why.split())))[: digest.MAX // 2]}\n"
            f"The factory starts nothing new. It asks Claude again every {minutes} min, and goes on by itself when Claude answers.\n"
            "Your step: nothing, if Claude has an outage. If the lines above say that a login has ended, run the command they name in a terminal, on the Mac that runs the factory."
        )
    elif last.works and TOLD_WORKS not in last.told:
        what, ping = TOLD_WORKS, False
        text = f"**Claude works again** ({ctx.org})\nIt had stopped answering on {last.since.astimezone():%A at %H:%M}. The factory goes on by itself. {NOTHING}"
    else:
        return
    if notify.bot_ready():
        _post(ctx, "needs_you", text, f"{LOGIN} {last.since} {what}", ping)
    else:
        log.warning("no Discord bot is set up in %s, so this alert is only here: %s", notify.bot_home(), text)
    ctx.event(LOGIN, what, "sent", to=iso(last.since))


def _alert(ctx, item, state, why, step, what):
    head, lines = f"**{state}** {digest.link(ctx, item)}: {what}.\nWhy: ", [f"Your step: {step}"]
    try:
        claim, failures = read_claim(ctx, item)[1], notes(ctx, item, "send-back")
    except GHError:
        claim = failures = None  # an alert without these links is better than none
    if failures and why.startswith(REASON.KEEPS_FAILING) and failures[-1][1]["reasons"][0] in why:  # not an older one, for a time limit
        lines.append(f"Last failure: <{digest.issue_url(ctx, item)}#issuecomment-{failures[-1][0]}>")
    if claim and claim["pr"]:
        lines.append(f"Pull request: <{digest.pr_url(claim['pr'])}>")
    end = "\n" + "\n".join(lines)
    why, room = (
        escape(" ".join(plain(why).split())),
        digest.MAX - len(head) - len(end),
    )  # one line: a session wrote it, so it may not add lines
    if len(why) > room:
        why = why[: room - 1].rstrip("\\") + "…"
    return head + why + end


def _post(ctx, kind, text, key, ping=False, components=None):
    cfg = load_config()
    if not cfg.guild:
        raise ConfigError(f"{config_path()} names no Discord server: run factory-bot setup --replace --guild <id> --owner <id>")
    channels = notify.SiteChannels(cfg.token, cfg.guild, ctx.org, ctx.cfg["discord"])
    channels.send(kind, text, key, cfg.owner if ping else None, components)


def on_tick(ctx):
    """What there is to say about Claude, and the digest, once it is time. One that is late (the Mac was off) still goes out the same day."""
    _outages(ctx)
    end_outage(ctx)  # it reads the board, which may fail: after the alerts. The next tick tells the end
    today = ctx.now().astimezone().date()
    end = _due(ctx, today)
    if ctx.now() < end or not notify.bot_ready():
        return
    events, name = telemetry.read(), f"site.{DIGEST}."
    sent = [date.fromisoformat(e["item"].removeprefix(name)) for e in events if e["item"].startswith(name)]
    last = max(sent, default=today - timedelta(days=1))
    if last >= today or not any(when(e["ts"]) < end for e in events):  # sent, or a factory younger than that
        return
    covered = [today - timedelta(days=n) for n in range((today - last).days)]  # a missed weekday counts
    weekly = ctx.cfg["digest_weekday"] in [telemetry.DAYS[d.weekday()] for d in covered]
    _post(ctx, "daily", digest.text(ctx, _due(ctx, last), end, weekly), f"{name}{today}")  # from the last one, so a missed day is in it
    ctx.event(f"{name}{today}", DIGEST, "sent")


def _due(ctx, day):
    return datetime.combine(day, time.fromisoformat(ctx.cfg["digest_time"])).astimezone()
