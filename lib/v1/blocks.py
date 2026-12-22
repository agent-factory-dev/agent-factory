"""Why an item is Blocked, and when code may unblock it (core/ontology-v1/blocks.yaml). Only outside-down is cleared by code:

  usage limit      after the reset; never counted
  Claude is down   once it answers (`ask_claude`); counted only while the outage is not confirmed, for then the failure may be the
                   ticket's own (a prompt too long, say), and that ticket must not go round for ever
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
    last_outage,
    plain,
    read_claim,
    session_failed,
    settle,
    update_claim,
    when,
)
from lib.v1.runner import QUESTION, poll_session, session_dir, start_session

AUTO_CLEARS = "auto-clears"
ASKER = "triager"  # it reads nothing and changes nothing
PROMPT = "This only tests the connection; there is no Idea to judge. Answer with this JSON object and nothing else: {}"
ANSWER = '{"matches": [], "impact": 1, "confidence": "low", "size": "S", "why": "connection test"}'


def reason_for(ctx, state, error):
    """The Block reason of a session error in `state` when the cause is outside the item, else None."""
    if error == USAGE_LIMIT:
        return ctx.onto.usage_limit(state)["reason"]
    return {CLAUDE_DOWN: REASON.OUTSIDE_DOWN, "api-error": REASON.OUTSIDE_DOWN, "needs-login": REASON.NEEDS_ACCESS}.get(error)


def ask_claude(ctx):
    """While Claude is down one small session asks it, with the login and the model of the last session that failed: at once, and once
    the outage is confirmed `outage_retry_seconds` after each time it did not answer. An answer, also that the usage limit is reached,
    lets the next session try."""
    down = claude_down(ctx)
    if down is None or ctx.now() < ask_again_at(ctx, down):
        return
    workdir = session_dir(ctx, QUESTION, ASKER, f"{down.seen:%Y%m%d%H%M%S}-{down.asked}")  # the next tick finds it again
    inputs = {"area": down.repo or None, "model_of": down.role or None, "seconds": ctx.cfg["limits_seconds"][LIMIT.LEASE]}
    try:
        got = poll_session(ctx, start_session(ctx, ASKER, PROMPT.format(ANSWER), workdir, inputs))
    except Exception as e:  # noqa: BLE001 the owner must hear of it: nothing starts until this works
        ctx.event(LOGIN, CLAUDE_DOWN, f"Claude could not be asked. The error: {type(e).__name__}: {e}")
        return
    if got is None:
        return
    answered = got.ok or got.error == USAGE_LIMIT or got.usage.get("tokens")
    if answered and got.error != CLAUDE_DOWN:
        ctx.event(LOGIN, CLAUDE_ANSWERS, f"down since {down.since:%Y-%m-%d %H:%M} UTC", **got.usage)
    else:
        ctx.event(
            LOGIN, CLAUDE_DOWN, got.why if got.error == CLAUDE_DOWN else f"Claude could not be asked: {session_failed(got.error, got.why)}"
        )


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
    outage = last_outage(ctx) if claim["error"] == CLAUDE_DOWN else None
    if outage and not outage.over:
        return
    counts, counted = claim["counts"], claim["error"] != USAGE_LIMIT and not (outage and outage.confirmed)
    cleared, most = counts.get(AUTO_CLEARS, 0), ctx.cfg["max_auto_clears"]
    if counted and cleared >= most:
        # the event first: written twice after a kill, it is one alert too many; never written, the owner hears nothing
        why = (ending or {}).get("why") or ""
        if not why.startswith(REASON.KEEPS_FAILING):  # else a kill came between the writes below
            was = plain(why) or "something outside the factory fails"
            why = f"{REASON.KEEPS_FAILING}: {was}. Times the factory tried again by itself: {cleared}, the most allowed"
        ctx.event(item, "reason-changed", why, STATE.BLOCKED, STATE.BLOCKED)
        if ending:  # the comment on the ticket says it too
            update_claim(ctx, item, ending={**ending, "why": why, "fields": {**ending["fields"], BLOCK_REASON: REASON.KEEPS_FAILING}})
        ctx.write_fields(item, {BLOCK_REASON: REASON.KEEPS_FAILING})
        return
    if not outage and ctx.now() < _clear_at(ctx, item, claim):
        return
    why = f"{reason} cleared: {f'{CLAUDE_DOWN} is over' if outage else 'the usage limit has reset'}"
    if counted:
        counts = {**counts, AUTO_CLEARS: cleared + 1}
        why = f"{reason} cleared by code, {cleared + 1} of at most {most}{f': {CLAUDE_DOWN} is over' if outage else ''}"
    # the count and the move are recorded in one write, so a kill neither counts twice nor loses the move
    ending = {"from": STATE.BLOCKED, "to": STATE.READY, "why": why, "fields": {BLOCK_REASON: None}}
    update_claim(ctx, item, counts=counts, ending=ending, retry_at=None)  # it has its place in the queue again at once
    settle(ctx, item)


def _clear_at(ctx, item, claim):
    if claim["retry_at"]:
        return when(claim["retry_at"])
    return ctx.entered(item, STATE.BLOCKED) + timedelta(seconds=ctx.cfg["limits_seconds"][LIMIT.LEASE])
