"""The Discord buttons and what each one does. lib/v1/reports/stages/bot.py hears the presses.

  pause, start           the functions behind `factory pause` and `factory start` (lib/v1/control/service.py)
  status                 what `factory status` tells, in a few words that fit a phone
  retry                  Blocked to Ready: the `unblock` move of human-moves.yaml, written by code
  drop                   closes the issue as not planned, as a person does on GitHub; control/stages/moves.py then makes the card Dropped

Retry and drop have no command. They act only while the item still waits for the owner, so a button of an old alert does no harm.
Every button may be pressed twice.
The site's buttons work from any thread, on a GitHub client of their own. Retry and drop use the tick's `ctx`: only the loop's thread may
do them, or a stage could see half of a move and take it for a person's.
"""

from collections import Counter

from bot.core import escape
from bot.gateway import button_row
from lib.v1.control import config, loop, service, site
from lib.v1.control.contracts import BLOCK_REASON, NOTHING, STATE, claude_down, key, limited_until, soon
from lib.v1.control.status import CODE_STATUS, STATUS
from lib.v1.github import core, issues
from lib.v1.reports import digest

SITE = ("pause", "start", "status")  # on the message with the controls
NAMED = 5  # lint: ok so many tickets are named, for a phone
COUNTED = (  # the words of the Status button for the cards the factory deals with by itself
    ("done", (STATE.DONE,)),
    ("being built", (STATE.TAKEN, STATE.BUILDING, STATE.SENT_BACK)),
    ("being tested", (STATE.CHECKING, STATE.CI, STATE.MERGING)),
    ("in the queue", (STATE.READY,)),
    ("new or being made into a ticket", (STATE.INBOX, STATE.SHAPING)),
    ("kept for later", (STATE.BACKLOG, STATE.PARKED)),
)
YOURS = {STATE.RETHINK: "to rethink", STATE.YOUR_MERGE: "with a pull request to merge"}
COLOURS = {"pause": "grey", "start": "green", "status": "blue", "retry": "blue", "drop": "red"}


def row(org, names, item=""):
    """One row of buttons, as Discord wants it."""
    return button_row([(name.capitalize(), f"v1:{org}:{name}:{item}", COLOURS[name]) for name in names])


def parse(org, custom_id):
    """(name, item) of a button that `row` made for this org, else None."""
    mark, _, rest = custom_id.partition(":")
    owner, _, rest = rest.partition(":")
    name, _, item = rest.partition(":")
    return (name, item) if (mark, owner) == ("v1", org) and name in COLOURS else None


def label(name, item):
    return f"**{name.capitalize()}**" + (f" on {_short(item)}" if item else "")


def press(ctx, name, item):
    """Do it, and return the text of the answer."""
    if name == "status":
        return _status(ctx)[: digest.MAX]
    if name in SITE:
        return service.set_paused(ctx.org, name == "pause")
    link, card = f"[{_short(item)}](<{digest.issue_url(ctx, item)}>)", ctx.gh.get_fields(item)
    if issues.get(ctx.core, *ctx.issue(item))["state"] == "closed":  # the card may not say so yet, as while paused
        return f"{link} is closed already, so nothing was changed. {NOTHING}"
    if card.get(STATUS) != card.get(CODE_STATUS):
        return f"Someone has just moved {link} on the board, so nothing was changed. If you still want this, press the button again in a few minutes."
    return (_retry if name == "retry" else _drop)(ctx, item, card.get(STATUS), link)


def _status(ctx):
    """What the factory is doing: it runs, or it could not have heard the button."""
    site_ = site.Site(ctx.org)
    try:
        cfg = config.parse(site_.fetch()[0])
        cards = loop.board(site_, cfg)
    except (site.SiteError, config.ConfigError, core.GHError, core.ConfigError) as e:
        return f"**The factory runs, but it cannot read its settings or its board on GitHub.** It looks again by itself.\nThe error: {escape(str(e))}\nIf the error names a command, run it in a terminal, on the Mac that runs the factory."
    head = "**Paused.** When you press Start, work goes on where it stopped." if cfg["paused"] else _running(ctx)
    count, named = Counter(card.status for card in cards), lambda s: _named(ctx, [c.name for c in cards if c.status == s])
    have = [f"{sum(count[s] for s in states)} {words}" for words, states in COUNTED if any(count[s] for s in states)]
    yours = [f"{count[s]} {words} ({named(s)})" for s, words in YOURS.items() if count[s]]
    lines, stopped = [head], count[STATE.BLOCKED]
    if have or not (yours or stopped):
        lines.append(f"Tickets and ideas: {', '.join(have) or 'none'}.")
    if yours or not stopped:
        lines.append(f"Waiting for you: {', '.join(yours) or 'nothing'}.")
    if stopped:  # not "waiting for you": some of these the factory clears by itself
        lines.append(f"{STATE.BLOCKED}: {stopped} ({named(STATE.BLOCKED)}).")
    if yours or stopped:
        lines.append("The comments on each ticket say what to do.")
    return "\n".join(lines)


def _running(ctx):
    if claude_down(ctx):
        return "**Running, but Claude does not answer.** Nothing new starts until it does. The factory asks again by itself."
    until = limited_until(ctx)
    if until:
        return f"**Running, but the Claude usage limit is reached.** Nothing new starts until {until.astimezone():%H:%M on %A}."
    return "**Running.**"


def _named(ctx, items):
    links = [f"[{_short(i)}](<{digest.issue_url(ctx, i)}>)" for i in items[:NAMED]]
    return ", ".join(links + ["…"] * (len(items) > NAMED))


def _short(item):
    repo, number = key(item)
    return f"{repo}#{number}"


def _retry(ctx, item, state, name):
    if state != STATE.BLOCKED:
        return f"{name} is not {STATE.BLOCKED} any more (it is in {state}), so there is nothing to retry. {NOTHING}"
    reason, move = ctx.fields(item).get(BLOCK_REASON), ctx.onto.move(STATE.BLOCKED, STATE.READY, "human")
    ctx.write_fields(item, {BLOCK_REASON: None})  # first: after a kill here it is still Blocked, and a second press goes on
    try:
        ctx.move(item, STATE.READY, "Retry pressed in Discord", who="human", what=move["id"])
    except Exception:
        ctx.write_fields(item, {BLOCK_REASON: reason})  # without it code would never clear an outside-down
        raise
    then = (
        "The factory is paused: press Start to have it go on."
        if ctx.cfg["paused"]
        else f"The factory takes it when its turn comes. {NOTHING}"
    )
    return f"{name} went from {STATE.BLOCKED} to {STATE.READY}. {then}"


def _drop(ctx, item, state, name):
    if state not in (STATE.BLOCKED, STATE.RETHINK):
        return f"{name} does not wait for you any more (it is in {state}), so it was left alone. To stop it, close the issue on GitHub as not planned."
    issues.close(ctx.core, *ctx.issue(item), "not_planned")
    at = "after you press Start, because the factory is paused" if ctx.cfg["paused"] else soon(ctx.cfg["poll_seconds"])
    return f"{name} is given up: its issue is closed as not planned. Its card moves to {STATE.DROPPED} {at}."
