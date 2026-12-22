"""Claim, lease and heartbeat: which Ready ticket is taken next, and how a dead worker's ticket comes back.

A claim is written in this order: Worker field, assignee, claim comment, Status (lib/v1/contracts.py take_claim, then the move).
Status is last, so a Taken ticket always has a claim. What a kill part-way leaves on a ticket that is not Taken yet is taken off at
the next tick, and the ticket queues again. All of it is on GitHub; nothing is kept between ticks.
"""

from lib.v1 import contracts, status
from lib.v1.boardbuild import fields as board_fields
from lib.v1.contracts import PRIORITY, STATE, TARGET_REPO, WORKER, key, when
from lib.v1.gh import hierarchy
from lib.v1.gh.core import GHError
from lib.v1.runner import beating

PRIORITIES = board_fields.spec()["issue-fields"][PRIORITY]["options"]  # p0 first
RETAKE = (STATE.TAKEN, STATE.BUILDING)  # an expired lease sends these back to Ready
LATER = (STATE.SENT_BACK, STATE.CHECKING, STATE.CI, STATE.MERGING)
BUSY = RETAKE + LATER  # a worker has it; in Your merge it waits for a person, so the worker is free
STAGE_CLAIMS = (STATE.INBOX, STATE.SHAPING)  # triage and shaping hold a claim while their session runs, and replace a dead one


def _each(items, fn, failed):
    """fn(name, item) for each (name, item). One that fails is added to `failed` and does not stop the others."""
    for name, item in items:
        try:
            fn(name, item)
        except Exception as e:  # noqa: BLE001
            failed.append((name, e))


def _report(failed):
    if failed:
        raise RuntimeError("; ".join(f"{name}: {type(e).__name__}: {e}" for name, e in failed)) from failed[0][1]


# ---- the queue ----


def is_first_ready(ctx, item):
    """Is this the first Ready card on the board? The loop calls the stage for each Ready card; one call per tick does the claiming."""
    ready = (c.name for c in ctx.board() if c.status == STATE.READY and not c.human_moved)
    return item == next(ready, None)


def claim_top(ctx):
    """Claim from the top of the queue (p0 first, then the oldest issue) until every worker has a ticket. A ticket that cannot be
    claimed now is passed over: blocked by an open issue, a split parent, held by another loop, or waiting after a failure."""
    free = ctx.cfg["workers"] - sum(c.fields.get(status.CODE_STATUS) in BUSY for c in ctx.board())
    if free <= 0 or contracts.limited_until(ctx):
        return
    queue, taken, failed = [], [], []

    def rank(name, card):
        got = ctx.fields(name)
        if got.get(status.STATUS) == got.get(status.CODE_STATUS) == STATE.READY:  # as GitHub has it now, not when the board was read
            priority = got.get(PRIORITY)
            place = PRIORITIES.index(priority) if priority in PRIORITIES else len(PRIORITIES)
            queue.append((place, key(name)[1], name, priority or "no priority"))

    def take(name, why):
        if len(taken) < free and _take(ctx, name, why):
            taken.append(name)

    ready = [c for c in ctx.board() if c.status == STATE.READY and not c.human_moved]
    _each([(c.name, c) for c in ready if c.fields.get(TARGET_REPO) in ctx.cfg["enabled_repos"]], rank, failed)
    _each([(name, f"top of the queue ({priority})") for _, _, name, priority in sorted(queue)], take, failed)
    _report(failed)


def _take(ctx, item, why):
    """Claim one ticket. True when this loop has it and it is Taken."""
    repo, number = ctx.issue(item)
    if any(b["state"] == "open" for b in hierarchy.blocked_by(ctx.core, repo, number)) or contracts.is_split_parent(ctx, item):
        return False
    claim = contracts.take_claim(ctx, item, "claimed", assignee=_login(ctx))
    if claim is None:
        return False
    if not claim["branch"]:  # a ticket that came back keeps the branch it had
        contracts.update_claim(ctx, item, branch=f"factory/{number}")
    ctx.move(item, STATE.TAKEN, why)
    return True


def _login(ctx):
    """The GitHub login the factory acts as, to try as the assignee. None for an App: GitHub gives it no user."""
    try:
        return ctx.core.rest("GET", "/user")["login"]
    except GHError:
        return None


# ---- the lease ----


def tend(ctx):
    """Each tick: extend the lease of every claim whose work goes on, then deal with the claims nobody extends (not while paused)."""
    cards = [c for c in ctx.board() if c.fields.get(WORKER) or c.fields.get(status.CODE_STATUS) in RETAKE]
    failed = []
    _each([(c.name, c) for c in cards], lambda name, card: _tend(ctx, name, card), failed)
    _report(failed)


def _tend(ctx, item, card):
    state = card.fields.get(status.CODE_STATUS)  # not the Status: a card a human dragged is still being worked on
    claim = contracts.read_claim(ctx, item)[1]
    held = claim is not None and not claim["outcome"]
    working = state in (*BUSY, *STAGE_CLAIMS, STATE.YOUR_MERGE)
    if held and working and beating(ctx, claim):
        _beat(ctx, item, claim)
        return
    if ctx.cfg["paused"] or card.human_moved:
        return
    ours = held and (claim["worker"], claim["host"]) == (ctx.worker, ctx.host)
    expired = held and when(claim["lease_until"]) <= ctx.now()
    if state in RETAKE and not held:
        ctx.move(item, STATE.READY, "no claim holds it")
    elif state in RETAKE and expired:
        why = f"no heartbeat from {claim['worker']}, lease ended {claim['lease_until']}; branch {claim['branch'] or 'none yet'} kept"
        contracts.end(ctx, item, "the lease ran out", STATE.READY, why)
    elif held and not working and (ours or expired):
        contracts.end(ctx, item, "stopped before the work began")
    elif state in (*LATER, STATE.YOUR_MERGE) and expired and not ours:  # another machine's: these states do not go back to Ready
        contracts.take_claim(ctx, item, claim["step"], assignee=_login(ctx))


def _beat(ctx, item, claim):
    """The heartbeat: the claim comment gets a new lease end, once per `heartbeat_seconds`."""
    lease = contracts.lease_end(ctx)
    if (when(lease) - when(claim["lease_until"])).total_seconds() >= ctx.cfg["heartbeat_seconds"]:
        contracts.update_claim(ctx, item, lease_until=lease)
