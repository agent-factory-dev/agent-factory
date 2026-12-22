"""How a stage runs a Claude session: start it, come back every tick, take the result. Nothing here waits.

    workdir = session_dir(ctx, claim["run_id"], "builder", rounds)
    handle = session_of(claim, workdir)
    if handle is None:
        handle = start_session(ctx, "builder", prompt, workdir, inputs)
        update_claim(ctx, item, session=handle)                # so a restarted loop finds it
    result = poll_session(ctx, handle)                         # None: still running, return and look again next tick

The real runner is lib/v1/session.py (D19); tests use the one in tests/v1/stubs.py (`ctx.sessions`). A runner has:
  start(ctx, role, prompt, workdir, inputs) -> handle    starts a process that outlives the loop, and returns within seconds:
                                                         cloning and preparing the repo happen in that process
  poll(ctx, handle) -> SessionResult | None              reads what the process left in workdir; None while it runs
  stop(ctx, handle)                                      ends the process and everything it started; fine when it has ended

After a restart there is no local state to read. The handle is in the claim comment, and `poll` works from it:
  the process runs, or its result is in workdir   as if nothing happened
  no process and no result (killed, a reboot)     error "lost"
  the handle is another machine's                 None; that claim gets no heartbeat from here, so its lease runs out
Killed between start and update_claim, the stage calls start again with the same workdir: one workdir is one session, so `start`
returns the handle of the one already there. That is why workdir comes from the run id, never from a random name.
"""

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from lib.v1 import events, ontology, triage
from lib.v1.contracts import (
    CLAUDE_DOWN,
    CLAUDE_WORKS,
    ERRORS,
    LIMIT,
    LOGIN,
    STATE,
    USAGE_LIMIT,
    WORKER,
    ContractError,
    back_off,
    backend,
    last_outage,
    limits_seen,
    outage_wait,
    read_events,
    session_name,
    validate,
    when,
)

log = logging.getLogger("factory.runner")

RESULT_SHAPE = {  # role (the config's `models` has the same names) -> the shape of its result JSON
    "builder": "builder-result",
    "researcher": "builder-result",
    "checker": "checker-verdict",
    "shaper": "shaper-result",
    "triager": "triage-result",
}
_BUILDS = (STATE.TAKEN, STATE.BUILDING, STATE.SENT_BACK)
WORKS_IN = {  # role -> the states in which its sessions run
    "builder": _BUILDS,
    "researcher": _BUILDS,
    "checker": (STATE.CHECKING,),
    "shaper": (STATE.SHAPING,),
    "triager": (STATE.INBOX,),
}


@dataclass
class SessionResult:
    ok: bool  # the session ended well and `result` has its role's shape
    result: dict = None  # the result JSON, validated; None unless ok
    bundle: Path = None  # a git bundle of the commits it made, already verified; builder and researcher only
    usage: dict = field(default_factory=dict)  # tokens, cost: pass on as `ctx.move(..., **result.usage)`
    error: str = None  # one of contracts.ERRORS, unless ok
    why: str = ""  # one line for a person
    retry_at: str = None  # usage-limit only: the reset, ISO, when it is known
    repo: str = None  # the repo in whose area it ran, and with whose login; None: the area for sessions without a repo

    @property
    def verdict(self):
        return (self.result or {}).get("verdict")


def session_dir(ctx, run_id, role, n):
    """The folder of one session. `n` tells this run's sessions of one role apart: the round, or "<round>-<retry>"."""
    return ctx.home / "v1" / "sessions" / f"{run_id}-{role}-{n}"


def session_of(claim, workdir):
    """The claim's session when it is the one of this workdir, else None: a claim may still name the last round's."""
    handle = claim["session"]
    return handle if handle and handle["workdir"] == str(workdir) else None


def _runner(ctx):
    return backend(ctx.sessions, "session")


def start_session(ctx, role, prompt, workdir, inputs=None):
    """Start a session, or find the one this workdir already has. inputs and the handle: contracts shapes "session-inputs", "session"."""
    if role not in RESULT_SHAPE:
        raise ontology.UnknownName("role", role, RESULT_SHAPE)
    if not str(prompt).strip():
        raise ContractError("a session needs a prompt")
    handle = _runner(ctx).start(ctx, role, prompt, Path(workdir), validate("session-inputs", inputs or {}))
    return validate("session", handle)


def poll_session(ctx, handle):
    """None while it runs (or when it is another machine's), else its SessionResult. Asking again gives the same answer."""
    handle = validate("session", handle)
    if handle["host"] != ctx.host:
        return None
    got = _runner(ctx).poll(ctx, handle)
    if got is None:
        return None
    if not got.ok:
        if got.error not in ERRORS:
            raise ontology.UnknownName("session error", got.error, ERRORS)
        if got.retry_at:
            try:
                when(got.retry_at)
            except (TypeError, ValueError):
                log.warning("a session gave a reset time that is not one: %r", got.retry_at)
                got.retry_at = None
        if got.error == USAGE_LIMIT and not any(seen >= when(handle["started_at"]) for seen, _ in limits_seen(ctx)):
            ctx.event(LOGIN, got.error, got.retry_at or back_off(ctx))  # it holds the whole login, not this item only
        if got.error == CLAUDE_DOWN and not is_question(handle):
            name = session_name(handle)
            if not any(e.get("what") == CLAUDE_DOWN and e["to"] == name for e in read_events(events.path())[0]):  # once per session
                ctx.event(LOGIN, got.error, got.why, frm=got.repo or "", to=name)
        return got
    try:
        got.result = validate(RESULT_SHAPE[handle["role"]], got.result)
    except ContractError as e:
        return SessionResult(ok=False, usage=got.usage, error="bad-result", why=str(e))
    last = last_outage(ctx)
    if (
        last
        and last.over
        and not last.works
        and handle["role"] == last.role
        and not is_question(handle)
        and when(handle["started_at"]) >= last.over
    ):
        ctx.event(LOGIN, CLAUDE_WORKS, "a session ended well", to=session_name(handle))
    return got


def end_outage(ctx):
    """End an outage that no session will end: Claude has answered, and since then none of the role that failed has tried. Its item
    was dropped, say, or its stage switched off. The wait lets the items that failed start again; one at work decides it instead."""
    last = last_outage(ctx)
    if not last or not last.over or last.works:
        return
    free = max([last.over, *(end for _, end in limits_seen(ctx))])  # under a usage limit nothing could try
    if ctx.awake_since(free) <= max(outage_wait(ctx), timedelta(seconds=ctx.cfg["limits_seconds"][LIMIT.LEASE])):
        return
    states = WORKS_IN[last.role]
    if set(states) <= {STATE.SHAPING, STATE.INBOX} and not triage.is_on(ctx.cfg):
        states = ()  # switched off: a session's result waits there
    if not any(card.status in states and card.fields.get(WORKER) for card in ctx.board()):
        ctx.event(LOGIN, CLAUDE_WORKS, "it answered, and no session has tried since")


QUESTION = "claude-question"  # the run id of the sessions that ask whether Claude answers (blocks.ask_claude)


def is_question(handle):
    return Path(handle["workdir"]).name.startswith(QUESTION)


def stop_session(ctx, handle):
    """End a session of this machine: its budget is used up, or the item was closed."""
    handle = validate("session", handle)
    if handle["host"] == ctx.host:
        _runner(ctx).stop(ctx, handle)


def beating(ctx, claim):
    """Should the heartbeat extend this claim's lease? Yes when it is ours and its session runs or has a result waiting (or it
    waits on something else, such as CI). No once the session is lost: then the lease runs out and the item is taken again."""
    if claim["outcome"] or (claim["worker"], claim["host"]) != (ctx.worker, ctx.host):
        return False
    got = poll_session(ctx, claim["session"]) if claim["session"] else None
    return got is None or got.error != "lost"
