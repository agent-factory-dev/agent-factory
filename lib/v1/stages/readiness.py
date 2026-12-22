"""Readiness stage: works no item. The loop calls `on_tick(core, cfg)` every tick; it measures each enabled repo on the
first tick after a start and once a day after that. The state is in lib/v1/readiness.py, because `stages.discover` loads
a new copy of this file each time."""

from datetime import UTC, datetime

from lib.v1 import readiness

handles = []


def run(item):
    raise NotImplementedError("the readiness stage handles no Status; call on_tick")


def on_tick(core, cfg, now=None):
    readiness.refresh(core, cfg, now or datetime.now(UTC))
