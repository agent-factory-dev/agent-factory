"""Discord, one-way: everything the factory posts by itself. Works no item.

  an item enters Blocked or Rethink   one alert: why, the link, the owner's one step, and its buttons (lib/v1/buttons.py)
  outside-down is cleared by code     "cleared"
  Claude is down, Claude works again  one alert each for the whole outage; the items it blocks and frees get none of their own
  once a day at `digest_time`         the digest (lib/v1/digest.py); on `digest_weekday` with the Ideas to pick, the Parked list and
                                      the week's metrics

It posts as the Discord bot, to the channel named after the org. The bot's home (bot/README.md) holds the token; without one, an
alert is a line in the loop's log. A post that fails raises, so the event comes again next tick (stages/__init__.py) and none is lost.
"""

import logging
from datetime import date, datetime, time, timedelta

from bot.core import ConfigError, config_path, escape, load_config
from lib import notify
from lib.v1 import buttons, digest, telemetry
from lib.v1.contracts import CLAUDE_DOWN, LOGIN, REASON, STATE, TOLD_DOWN, TOLD_WORKS, last_outage, notes, outage_wait, read_claim, when
from lib.v1.gh.core import GHError

log = logging.getLogger("factory.alerts")

when_paused = True
DIGEST = "digest"  # the event of a digest that was sent


def on_event(ctx, event):
    if not telemetry.is_move(event):
        return
    item, to, why, names = event["item"], event["to"], event["why"], ()
    if why.startswith(REASON.OUTSIDE_DOWN) and CLAUDE_DOWN in why:  # contracts.block and blocks.review put it there
        _outage(ctx)
        return
    if to == STATE.BLOCKED:
        reason = why.partition(":")[0]
        known = ctx.onto.block_reasons.get(reason, {})
        step = known.get("owner-step", "Read the ticket.").replace("N times", f"{ctx.cfg['max_auto_clears']} times")
        text, ping, names = _alert(ctx, item, to, why, step), not known.get("code-may-clear"), ("retry", "drop")
    elif to == STATE.RETHINK:
        repo, number = ctx.issue(item)
        step = f"In Claude Code, run `/rethink {repo.split('/')[1]}#{number}`. To drop it, close the issue as not planned."
        text, ping, names = _alert(ctx, item, to, why, step), True, ("drop",)
    elif (event["from"], to) == (STATE.BLOCKED, STATE.READY) and event["what"] == ctx.onto.move(STATE.BLOCKED, to, "code")["id"]:
        text, ping = f"**Cleared: {REASON.OUTSIDE_DOWN}** {digest.link(ctx, item)}\nNothing to do: it is in {to} again.", False
    else:
        return
    if notify.bot_ready():
        _post(ctx, text, f"{event['ts']} {item} {event['what']}", ping, buttons.row(ctx.org, names, item) if names else None)
    else:
        log.warning("no Discord bot is set up in %s, so this alert is only here: %s", notify.bot_home(), text)


def _outage(ctx):
    """Tell the owner once that Claude is down, and once that a session has worked again; the second also when the first could not be sent."""
    last = last_outage(ctx)
    if last is None or not last.confirmed:
        return
    if not last.works and TOLD_DOWN not in last.told:
        what, ping = TOLD_DOWN, True
        minutes = outage_wait(ctx) // timedelta(minutes=1)
        text = (
            f"**No answer from Claude** ({ctx.org})\nWhy: {escape(' '.join(last.why.split()))[: digest.MAX // 2]}\n"
            f"The factory starts nothing new. It asks again every {minutes} min and goes on by itself once sessions work.\n"
            "Your step: nothing for an outage. If the login has ended, renew it."
        )
    elif last.works and TOLD_WORKS not in last.told:
        what, ping = TOLD_WORKS, False
        text = f"**Claude works again** ({ctx.org})\nThe trouble began on {last.since.astimezone():%A %H:%M}. Nothing to do: the factory goes on."
    else:
        return
    if notify.bot_ready():
        _post(ctx, text, f"{LOGIN} {last.since} {what}", ping)
    else:
        log.warning("no Discord bot is set up in %s, so this alert is only here: %s", notify.bot_home(), text)
    ctx.event(LOGIN, what, "sent")


def _alert(ctx, item, state, why, step):
    head, lines = f"**{state}** {digest.link(ctx, item)}\nWhy: ", [f"Your step: {step}"]
    try:
        claim, failures = read_claim(ctx, item)[1], notes(ctx, item, "send-back")
    except GHError:
        claim = failures = None  # an alert without these links is better than none
    if failures and why.startswith(REASON.KEEPS_FAILING) and failures[-1][1]["reasons"][0] in why:  # not an older one, for a time limit
        lines.append(f"Last failure: <{digest.issue_url(ctx, item)}#issuecomment-{failures[-1][0]}>")
    if claim and claim["pr"]:
        lines.append(f"PR: <{digest.pr_url(claim['pr'])}>")
    end = "\n" + "\n".join(lines)
    why, room = escape(" ".join(why.split())), digest.MAX - len(head) - len(end)  # one line: a session wrote it, so it may not add lines
    if len(why) > room:
        why = why[: room - 1].rstrip("\\") + "…"
    return head + why + end


def _post(ctx, text, key, ping=False, components=None):
    cfg = load_config()
    if not cfg.guild:
        raise ConfigError(f"{config_path()} names no Discord server yet: run factory-bot once, it fills that in")
    notify.BotChannel(cfg.token, cfg.guild, notify.bot_channel_name(ctx.org)).send(text, key, cfg.owner if ping else None, components)


def on_tick(ctx):
    """What there is to say about Claude, and the digest, once it is time. One that is late (the Mac was off) still goes out the same day."""
    _outage(ctx)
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
    _post(ctx, digest.text(ctx, _due(ctx, last), end, weekly), f"{name}{today}")  # from the last one, so a missed day is in it
    ctx.event(f"{name}{today}", DIGEST, "sent")


def _due(ctx, day):
    return datetime.combine(day, time.fromisoformat(ctx.cfg["digest_time"])).astimezone()
