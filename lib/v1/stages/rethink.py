"""Applies what the owner decided in a /rethink session (skills/rethink/): a `rethink` drop file about an item in Rethink.

  shape  the issue gets the rewritten text, and goes to Shaping
  drop   the issue is closed as not planned, and goes to Dropped

Either way a comment says why; the shaper reads it. The text the issue had stays in GitHub's edit history.
The comment is written first and carries the file's name, so a tick after a kill goes on, and knows an item that has moved already.
A file about an item that is not in Rethink goes to `drop/bad/` with an event, and changes nothing.
"""

from lib.v1 import filing
from lib.v1.contracts import STATE, key
from lib.v1.gh import issues
from lib.v1.stages import _drop


def on_tick(ctx):
    _drop.take(ctx, filing.RETHINK, _apply)


def _apply(ctx, path, data):
    card = next((c for c in ctx.board() if key(c.name) == key(data["item"])), None)
    if card is None:
        raise _drop.Refused(f"{data['item']} is not on the board")
    if card.human_moved:
        raise RuntimeError(f"a person moved {card.name}, and that is not settled yet")
    item, (repo, number) = card.name, ctx.issue(card.name)
    mark, text = filing.verdict_comment(path.stem, data)
    begun = any((c["body"] or "").startswith(mark) for c in issues.comments(ctx.core, repo, number))
    if card.status != STATE.RETHINK:
        if begun:  # killed after the move; or the owner closed the issue since, and that counts
            return
        raise _drop.Refused(f"{item} is in {card.status}, not in {STATE.RETHINK}")
    if not begun:
        issues.comment(ctx.core, repo, number, text)
    if data["verdict"] == filing.SHAPE:
        issues.edit_body(ctx.core, repo, number, data["body"])
        ctx.move(item, STATE.SHAPING, f"rethought: {data['why']}")
    else:
        issues.close(ctx.core, repo, number, "not_planned")
        ctx.move(item, STATE.DROPPED, f"rethought: {data['why']}")
