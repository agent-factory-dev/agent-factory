"""The timers of core/ontology-v1/timeouts.yaml for the factory's states, and the Blocked state (lib/v1/blocks.py).

Each tick, an item over the limit of its state has its session stopped and goes where its row says. The lease belongs to
stages/claim.py, Shaping to stages/shaping.py, Parked to stages/triage.py. This hook runs before claim's, so the Building budget
wins over an expired lease. Four things come before the move:
  a good result is waiting (the loop was paused or down)   its stage gets one tick to use it
  the session ended for a cause outside the item           Blocked for that cause (a usage limit: outside-down), not for the timer
  the first time in Checking                               the checker is stopped and gets one more limit; stages/check.py starts it again
  a Claude usage limit                                     no session can start, so Taken, Sent back and Checking count from its reset
"""

import logging
from datetime import timedelta
from http import HTTPStatus

from lib.v1 import blocks
from lib.v1.contracts import LIMIT, STATE, block, end, limits_seen, parse_ref, read_claim, timers, update_claim
from lib.v1.gh import pulls
from lib.v1.gh.core import GHError
from lib.v1.runner import poll_session, stop_session

log = logging.getLogger("factory.timeouts")

handles = [STATE.BLOCKED]
OTHERS = (LIMIT.LEASE, LIMIT.SHAPING, LIMIT.PARKED_ARCHIVE)
NEEDS_CLAUDE = (STATE.TAKEN, STATE.SENT_BACK, STATE.CHECKING)
ROLES = {STATE.BUILDING: ("builder", "researcher"), STATE.CHECKING: ("checker",)}  # whose result the state waits for
# In the claim's counts, as the time it happened (epoch seconds): one from before this visit to the state does not count.
EXTRA_TICK, RECHECK = "extra-tick-at", "recheck-at"


def run(ctx, item):
    blocks.review(ctx, item)


def on_tick(ctx):
    reset = max((at for _, at in limits_seen(ctx)), default=None)
    failed = []
    for card in list(ctx.board()):
        row, seconds = next(((t, s) for t, s in timers(ctx, card.status) if t["limit"] not in OTHERS), (None, None))
        if row is None or card.human_moved:
            continue
        try:
            _check(ctx, card.name, row, timedelta(seconds=seconds), reset)
        except Exception as e:  # noqa: BLE001 one bad item must not stop the other timers
            e.add_note(card.name)
            failed.append(e)
    if failed:
        raise ExceptionGroup("timers", failed)


def _check(ctx, item, row, limit, reset):
    state = row["state"]
    entered = ctx.entered(item, state)
    start = max(entered, reset) if reset and state in NEEDS_CLAUDE else entered
    if ctx.now() - start <= limit:
        return
    claim = read_claim(ctx, item)[1]
    counts, now = claim["counts"], int(ctx.now().timestamp())
    got = _session_result(ctx, state, claim)
    if _waiting(ctx, state, claim, got) and counts.get(EXTRA_TICK, 0) < entered.timestamp():
        update_claim(ctx, item, counts={**counts, EXTRA_TICK: now})
        return
    why = f"in {state} longer than {limit}"
    if got and (reason := blocks.reason_for(ctx, state, got.error)):
        block(ctx, item, reason, f"{got.why} ({why})", error=got.error, retry_at=got.retry_at, **got.usage)
        return
    if state == STATE.CHECKING:
        again = counts.get(RECHECK, 0)
        if again < entered.timestamp():
            update_claim(ctx, item, counts={**counts, RECHECK: now})  # before the stop: a kill between them grants no second one
            _stop(ctx, claim)
            return
        if now - again <= limit.total_seconds():
            return
    _stop(ctx, claim)
    usage = got.usage if got else {}
    if row["to"] == STATE.BLOCKED:
        block(ctx, item, row["reason"], why, **usage)
    else:
        end(ctx, item, f"{row['limit']} limit", row["to"], why, **usage)


def _stop(ctx, claim):
    if claim["session"]:
        stop_session(ctx, claim["session"])


def _session_result(ctx, state, claim):
    """The result of the session this state waits for, or None: it still runs, or the claim names another state's session."""
    session = claim["session"]
    return poll_session(ctx, session) if session and session["role"] in ROLES.get(state, ()) else None


def _waiting(ctx, state, claim, got):
    """Is there a good result the stage has not used yet: the session's, finished CI checks, or a merged PR?"""
    if state not in (STATE.CI, STATE.MERGING):
        return bool(got and got.ok)
    repo, number = parse_ref(claim["pr"])
    try:
        pr = pulls.get(ctx.core, repo, number)
        if state == STATE.MERGING:
            return pr["merged"]
        # one finished check is enough: which of them are required is for stages/ci.py to know
        return any(run["status"] == "completed" for run in pulls.checks(ctx.core, repo, pr["head"]["sha"]))
    except GHError as e:
        if e.status not in (HTTPStatus.NOT_FOUND, HTTPStatus.FORBIDDEN):
            raise  # GitHub is down: look again next tick
        log.warning("%s cannot be read, so the timer goes on: %s", claim["pr"], e)
        return False
