"""The Discord buttons and what each one does. lib/v1/stages/bot.py hears the presses.

  pause, start, status   the functions behind `factory pause`, `factory start` and `factory status` (lib/v1/control.py)
  retry                  Blocked to Ready: the `unblock` move of human-moves.yaml, written by code
  drop                   closes the issue as not planned, as a person does on GitHub; stages/moves.py then makes the card Dropped

Retry and drop have no command. They act only while the item still waits for the owner, so a button of an old alert does no harm.
Every button may be pressed twice.
The site's buttons work from any thread, on a GitHub client of their own. Retry and drop use the tick's `ctx`: only the loop's thread may
do them, or a stage could see half of a move and take it for a person's.
"""

from bot.gateway import button_row
from lib.v1 import control, digest
from lib.v1.contracts import BLOCK_REASON, STATE, key
from lib.v1.gh import issues
from lib.v1.status import CODE_STATUS, STATUS

SITE = ("pause", "start", "status")  # on the message with the controls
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
        lines = "\n".join(control.status(ctx.org)).replace("`", "'")
        return f"```\n{lines[: digest.MAX]}\n```"
    if name in SITE:
        return control.set_paused(ctx.org, name == "pause")
    link, card = f"[{_short(item)}](<{digest.issue_url(ctx, item)}>)", ctx.gh.get_fields(item)
    if issues.get(ctx.core, *ctx.issue(item))["state"] == "closed":  # the card may not say so yet, as while paused
        return f"{link} is closed already, so nothing was done."
    if card.get(STATUS) != card.get(CODE_STATUS):
        return f"{link} was just moved by hand, so nothing was done. Look again after the next tick."
    return (_retry if name == "retry" else _drop)(ctx, item, card.get(STATUS), link)


def _short(item):
    repo, number = key(item)
    return f"{repo}#{number}"


def _retry(ctx, item, state, name):
    if state != STATE.BLOCKED:
        return f"{name} is not Blocked any more (it is in {state}), so there is nothing to retry."
    reason, move = ctx.fields(item).get(BLOCK_REASON), ctx.onto.move(STATE.BLOCKED, STATE.READY, "human")
    ctx.write_fields(item, {BLOCK_REASON: None})  # first: after a kill here it is still Blocked, and a second press goes on
    try:
        ctx.move(item, STATE.READY, "Retry pressed in Discord", who="human", what=move["id"])
    except Exception:
        ctx.write_fields(item, {BLOCK_REASON: reason})  # without it code would never clear an outside-down
        raise
    return f"{name} went from {STATE.BLOCKED} to {STATE.READY}. The factory takes it when its turn comes."


def _drop(ctx, item, state, name):
    if state not in (STATE.BLOCKED, STATE.RETHINK):
        return (
            f"{name} does not wait for you any more (it is in {state}), so it was left alone. To stop it, close the issue as not planned."
        )
    issues.close(ctx.core, *ctx.issue(item), "not_planned")
    return f"{name} is closed as not planned. Its card goes to {STATE.DROPPED} at the next tick that is not paused."
