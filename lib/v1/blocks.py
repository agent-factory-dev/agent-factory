"""Why an item is Blocked, and when code may unblock it (core/ontology-v1/blocks.yaml). Only outside-down is cleared by code:

  usage limit      after the reset; never counted
  Claude is down   once it answers (`ask_claude`); counted, so a ticket that Claude fails on each time does not go round for ever
  any other cause  after `retry_at`, or one lease; at most `max_auto_clears` times per item, then the reason becomes keeps-failing

Only Claude is asked first: a session of its own does that, so no ticket is used up to find out. For the others the item goes to Ready
and its next run shows whether the outside is back. The count is `auto-clears` in the claim. Every other reason waits for a person.
"""

from datetime import timedelta

from lib.v1.contracts import (
    BLOCK_REASON,
    CLAUDE_ANSWERS,
    CLAUDE_DOWN,
    LIMIT,
    LOGIN,
    REASON,
    STATE,
    USAGE_LIMIT,
    ask_again_at,
    claude_down,
    read_claim,
    settle,
    update_claim,
    when,
)
from lib.v1.runner import poll_session, session_dir, start_session

AUTO_CLEARS = "auto-clears"
ASKER = "triager"  # the role with the cheapest model
QUESTION = "This only tests the connection; there is no Idea to judge. Answer with this JSON object and nothing else: {}"
ANSWER = '{"matches": [], "impact": 1, "confidence": "low", "size": "S", "why": "connection test"}'


def reason_for(ctx, state, error):
    """The Block reason of a session error in `state` when the cause is outside the item, else None."""
    if error == USAGE_LIMIT:
        return ctx.onto.usage_limit(state)["reason"]
    return {CLAUDE_DOWN: REASON.OUTSIDE_DOWN, "api-error": REASON.OUTSIDE_DOWN, "needs-login": REASON.NEEDS_ACCESS}.get(error)


def ask_claude(ctx):
    """While Claude is down: `outage_retry_seconds` after the last try, one small session asks again, with the login of the session
    that found it down. Any answer ends the outage, also one that says the usage limit is reached (which then holds by itself)."""
    down = claude_down(ctx)
    if down is None or ctx.now() < (again := ask_again_at(ctx, down)):
        return
    workdir = session_dir(ctx, "claude-check", ASKER, f"{down.seen:%Y%m%d%H%M%S}")  # one per try: the next tick finds it again
    inputs = {"repo": down.repo or None, "seconds": int((again - down.seen).total_seconds())}
    got = poll_session(ctx, start_session(ctx, ASKER, QUESTION.format(ANSWER), workdir, inputs))
    if got is None or got.error == CLAUDE_DOWN:  # the runner has written down that it is still down
        return
    if got.ok or got.error == USAGE_LIMIT or got.usage.get("tokens"):
        ctx.event(LOGIN, CLAUDE_ANSWERS, f"down since {down.since:%Y-%m-%d %H:%M} UTC", **got.usage)
    else:
        ctx.event(LOGIN, CLAUDE_DOWN, f"it could not be asked, {got.error}: {got.why}", frm=down.repo)


def review(ctx, item):
    """Look at one Blocked item: clear it, change its reason to keeps-failing, or leave it."""
    claim = read_claim(ctx, item)[1]
    ending = claim["ending"]
    if ending and (ending["from"], ending["to"]) == (STATE.BLOCKED, STATE.READY):
        settle(ctx, item)  # a kill cut the clear short: already counted, so only finish it
        return
    reason = ctx.fields(item).get(BLOCK_REASON)
    if not reason or not ctx.onto.block_reasons[reason].get("code-may-clear"):
        return
    outage = claim["error"] == CLAUDE_DOWN
    if outage and claude_down(ctx):
        return
    counts, counted = claim["counts"], claim["error"] != USAGE_LIMIT
    cleared, most = counts.get(AUTO_CLEARS, 0), ctx.cfg["max_auto_clears"]
    if counted and cleared >= most:
        # the event first: written twice after a kill, it is one alert too many; never written, the owner hears nothing
        why = f"{REASON.KEEPS_FAILING}: {reason} again after {cleared} of at most {most} clears by code"
        ctx.event(item, "reason-changed", why, STATE.BLOCKED, STATE.BLOCKED)
        ctx.write_fields(item, {BLOCK_REASON: REASON.KEEPS_FAILING})
        return
    if not outage and ctx.now() < _clear_at(ctx, item, claim):
        return
    why = f"{reason} cleared: the usage limit has reset"
    if counted:
        counts = {**counts, AUTO_CLEARS: cleared + 1}
        why = f"{reason} cleared by code, {cleared + 1} of at most {most}{f': {CLAUDE_DOWN} is over' if outage else ''}"
    # the count and the move are recorded in one write, so a kill neither counts twice nor loses the move
    ending = {"from": STATE.BLOCKED, "to": STATE.READY, "why": why, "fields": {BLOCK_REASON: None}}
    update_claim(ctx, item, counts=counts, ending=ending)
    settle(ctx, item)


def _clear_at(ctx, item, claim):
    if claim["retry_at"]:
        return when(claim["retry_at"])
    return ctx.entered(item, STATE.BLOCKED) + timedelta(seconds=ctx.cfg["limits_seconds"][LIMIT.LEASE])
