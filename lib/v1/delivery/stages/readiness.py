"""Readiness stage: works no item. The loop calls `on_tick(ctx)` every tick; it measures each enabled repo on the
first tick after a start and once a day after that. The state is in lib/v1/delivery/readiness.py, because `pipeline.discover` loads
a new copy of this file each time."""

from lib.v1.delivery import readiness


def on_tick(ctx):
    readiness.refresh(ctx.core, ctx.cfg, ctx.now())
