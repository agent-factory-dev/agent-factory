"""Discord, one-way: everything the factory posts by itself. Works no item.

  an item enters Blocked or Rethink   one alert: why, the link, the owner's one step
  outside-down is cleared by code     "cleared"
  once a day at `digest_time`         the digest (lib/v1/digest.py); on `digest_weekday` with the Parked list

It posts as the Discord bot, to the channel named after the org. The bot's home (bot/README.md) holds the token; without one, an
alert is a line in the loop's log. A post that fails raises, so the event comes again next tick (stages/__init__.py) and none is lost.
"""

import logging
from datetime import datetime, time, timedelta

from bot.core import ConfigError, config_path, escape, load_config
from lib import notify
from lib.v1 import digest, telemetry
from lib.v1.contracts import REASON, STATE, read_claim, when
from lib.v1.gh.core import GHError

log = logging.getLogger("factory.alerts")

when_paused = True
DIGEST = "digest"  # the event of a digest that was sent
WHY = 500  # lint: ok characters of a reason: the whole alert has to fit in one Discord message


def on_event(ctx, event):
    if not telemetry.is_move(event):
        return
    item, to, why = event["item"], event["to"], event["why"]
    if to == STATE.BLOCKED:
        reason = why.partition(":")[0]
        known = ctx.onto.block_reasons.get(reason, {})
        step = known.get("owner-step", "Read the ticket.").replace("N times", f"{ctx.cfg['max_auto_clears']} times")
        text, ping = _alert(ctx, item, to, why, step), not known.get("code-may-clear")
    elif to == STATE.RETHINK:
        repo, number = ctx.issue(item)
        step = f"In Claude Code, run `/rethink {repo.split('/')[1]}#{number}`. To drop it, close the issue as not planned."
        text, ping = _alert(ctx, item, to, why, step), True
    elif (event["from"], to) == (STATE.BLOCKED, STATE.READY) and event["what"] == ctx.onto.move(STATE.BLOCKED, to, "code")["id"]:
        text, ping = f"**Cleared: {REASON.OUTSIDE_DOWN}** {digest.link(ctx, item)}\nNothing to do: it is in {to} again.", False
    else:
        return
    if notify.bot_ready():
        _post(ctx, text, f"{event['ts']} {item} {event['what']}", ping)
    else:
        log.warning("no Discord bot is set up in %s, so this alert is only here: %s", notify.bot_home(), text)


def _alert(ctx, item, state, why, step):
    lines = [f"**{state}** {digest.link(ctx, item)}", f"Why: {escape(why[:WHY])}", f"Your step: {step}"]
    try:
        claim = read_claim(ctx, item)[1]
    except GHError:
        claim = None  # an alert without the PR is better than none
    if claim and claim["pr"]:
        lines.append(f"PR: <{digest.pr_url(claim['pr'])}>")
    return "\n".join(lines)


def _post(ctx, text, key, ping=False):
    cfg = load_config()
    if not cfg.guild:
        raise ConfigError(f"{config_path()} names no Discord server yet: run factory-bot once, it fills that in")
    notify.BotChannel(cfg.token, cfg.guild, notify.bot_channel_name(ctx.org)).send(text, key, cfg.owner if ping else None)


def on_tick(ctx):
    """The digest, once it is time. One that is late (the Mac was off) still goes out the same day."""
    today = ctx.now().astimezone().date()
    start, end = (datetime.combine(d, time.fromisoformat(ctx.cfg["digest_time"])).astimezone() for d in (today - timedelta(days=1), today))
    if ctx.now() < end or not notify.bot_ready():
        return
    name, events = f"site.{DIGEST}.{today}", telemetry.read()
    if any(e["item"] == name for e in events) or not any(when(e["ts"]) < end for e in events):  # sent, or a factory younger than that
        return
    parked = telemetry.DAYS[today.weekday()] == ctx.cfg["digest_weekday"]
    _post(ctx, digest.text(ctx, start, end, parked), name)
    ctx.event(name, DIGEST, "sent")
