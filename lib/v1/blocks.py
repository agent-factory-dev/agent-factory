"""Why an item is Blocked, and when code may unblock it (core/ontology-v1/blocks.yaml). Only outside-down is cleared by code:

  usage limit      after the reset; never counted
  any other cause  after `retry_at`, or one lease; at most `max_auto_clears` times per item, then the reason becomes keeps-failing

The clear has no separate probe: the item goes to Ready, and its next run shows whether the outside is back. The count is
`auto-clears` in the claim. Every other reason waits for a person.
"""

from datetime import timedelta

from lib.v1.contracts import BLOCK_REASON, LIMIT, REASON, STATE, USAGE_LIMIT, read_claim, settle, update_claim, when

AUTO_CLEARS = "auto-clears"


def reason_for(ctx, state, error):
    """The Block reason of a session error in `state` when the cause is outside the item, else None."""
    if error == USAGE_LIMIT:
        return ctx.onto.usage_limit(state)["reason"]
    return {"api-error": REASON.OUTSIDE_DOWN, "needs-login": REASON.NEEDS_ACCESS}.get(error)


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
    counts, counted = claim["counts"], claim["error"] != USAGE_LIMIT
    cleared, most = counts.get(AUTO_CLEARS, 0), ctx.cfg["max_auto_clears"]
    if counted and cleared >= most:
        # the event first: written twice after a kill, it is one alert too many; never written, the owner hears nothing
        why = f"{REASON.KEEPS_FAILING}: {reason} again after {cleared} of at most {most} clears by code"
        ctx.event(item, "reason-changed", why, STATE.BLOCKED, STATE.BLOCKED)
        ctx.write_fields(item, {BLOCK_REASON: REASON.KEEPS_FAILING})
        return
    if ctx.now() < _clear_at(ctx, item, claim):
        return
    why = f"{reason} cleared: the usage limit has reset"
    if counted:
        counts = {**counts, AUTO_CLEARS: cleared + 1}
        why = f"{reason} cleared by code, {cleared + 1} of at most {most}"
    # the count and the move are recorded in one write, so a kill neither counts twice nor loses the move
    ending = {"from": STATE.BLOCKED, "to": STATE.READY, "why": why, "fields": {BLOCK_REASON: None}}
    update_claim(ctx, item, counts=counts, ending=ending)
    settle(ctx, item)


def _clear_at(ctx, item, claim):
    if claim["retry_at"]:
        return when(claim["retry_at"])
    return ctx.entered(item, STATE.BLOCKED) + timedelta(seconds=ctx.cfg["limits_seconds"][LIMIT.LEASE])
