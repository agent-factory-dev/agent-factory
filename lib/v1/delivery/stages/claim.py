"""Claim stage: takes the top Ready ticket, keeps the lease of running work, and sends a dead worker's ticket back to Ready.
The rules are in lib/v1/delivery/claim.py."""

from lib.v1.control.contracts import STATE
from lib.v1.delivery import claim

handles = [STATE.READY]
when_paused = True  # on_tick only: the sessions that run keep their lease


def run(ctx, item):
    if claim.is_first_ready(ctx, item):
        claim.claim_top(ctx)


def on_tick(ctx):
    claim.tend(ctx)
