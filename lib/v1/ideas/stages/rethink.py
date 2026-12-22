"""Applies what the owner decided in a /rethink session (skills/rethink/): a `rethink` drop file about an item in Rethink.

  shape  the issue gets the rewritten text, and goes to Shaping
  drop   the issue is closed as not planned, and goes to Dropped

Either way a comment says why; the shaper reads it. The text the issue had stays in GitHub's edit history.
The comment is written first, so a tick after a kill goes on, and knows an item that this file has moved already. An item is moved to
Dropped before its issue is closed: a closed issue in Rethink would be logged as closed by a person.
When two verdicts wait for one item, the newest counts (`factory drop` puts the time in the name).
A file about an item that is not in Rethink goes to `drop/bad/` with an event, and changes nothing.
"""

from lib.v1.control.contracts import STATE, key
from lib.v1.github import issues
from lib.v1.ideas import filing
from lib.v1.ideas.stages import _drop


def on_tick(ctx):
    _drop.take(ctx, filing.RETHINK, _apply, last_first=True)


def _apply(ctx, path, data):
    card = next((c for c in ctx.board() if key(c.name) == key(data["item"])), None)
    if card is None:
        raise _drop.Refused(f"{data['item']} is not on the board")
    if card.human_moved:
        raise RuntimeError(f"a person moved {card.name}, and that is not settled yet")
    item, (repo, number) = card.name, ctx.issue(card.name)
    text, why = filing.verdict_comment(path.stem, data), f"rethought: {data['why']}"
    begun = text.partition("\n")[0] in [c["body"].partition("\n")[0] for c in issues.comments(ctx.core, repo, number)]
    if card.status != STATE.RETHINK and not begun:
        raise _drop.Refused(f"{item} is in {card.status}, not in {STATE.RETHINK}")
    if not begun:
        issues.comment(ctx.core, repo, number, text)
    if data["verdict"] == filing.SHAPE:
        if card.status == STATE.RETHINK:
            ctx.core.rest("PATCH", f"/repos/{repo}/issues/{number}", {"body": data["body"], "state": "open"})  # a person may have closed it
            ctx.move(item, STATE.SHAPING, why)
        return
    if card.status == STATE.RETHINK:
        ctx.move(item, STATE.DROPPED, why)
    issues.close(ctx.core, repo, number, "not_planned")
