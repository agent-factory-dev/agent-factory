"""The drop folder, `$AGENT_FACTORY_HOME/drop/`: how a Claude session hands Ideas to the factory without a GitHub login.

Each tick, every `<name>.json` in it (the drop-file shape of lib/v1/control/contracts.py; write it with `contracts.drop`) is filed as a Dump
and its Ideas, or as Ideas under the ticket they came from, and moved to `drop/done/`. A file that can never be filed goes to
`drop/bad/` with an event, and nothing of it is filed. When GitHub fails, the file stays and the next tick goes on with it.
A `rethink` file is left to rethink.py.
"""

from datetime import UTC, datetime

from lib.v1.ideas import filing
from lib.v1.ideas.stages import _drop


def on_tick(ctx):
    _drop.take(ctx, filing.IDEAS, _file)


def _file(ctx, path, data):
    filing.file_drop(ctx, path.stem, data, datetime.fromtimestamp(path.stat().st_mtime, UTC))
