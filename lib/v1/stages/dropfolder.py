"""The drop folder, `$AGENT_FACTORY_HOME/drop/`: how a Claude session hands Ideas to the factory without a GitHub login.

Each tick, every `<name>.json` in it (the drop-file shape of lib/v1/contracts.py; write it with `contracts.drop`) is filed as a Dump
and its Ideas, or as Ideas under the ticket they came from, and moved to `drop/done/`. A file that can never be filed goes to
`drop/bad/` with an event, and nothing of it is filed. When GitHub fails, the file stays and the next tick goes on with it.
A `rethink` file is left where it is.
"""

from datetime import UTC, datetime

from lib.v1 import filing
from lib.v1.contracts import ContractError


def on_tick(ctx):
    folder, failed = ctx.home / "drop", []
    for path in sorted(folder.glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            _file(ctx, folder, path)
        except Exception as e:  # noqa: BLE001 one file must not stop the others
            failed.append(f"{path.name}: {type(e).__name__}: {e}")
    if failed:
        raise RuntimeError("not filed yet, next tick tries again: " + "; ".join(failed))


def _file(ctx, folder, path):
    try:
        if (folder / "done" / path.name).exists():
            raise ContractError("a file of this name was filed before; give it a new name")
        data = filing.read_drop(ctx, path)
    except ContractError as e:
        ctx.event(f"site.drop.{path.name}", "drop-file-refused", f"moved to drop/bad: {e}")  # first: a kill here repeats it, never loses it
        _archive(path, folder / "bad")
        return
    if data["kind"] == filing.IDEAS:
        filing.file_drop(ctx, path.stem, data, datetime.fromtimestamp(path.stat().st_mtime, UTC))
        _archive(path, folder / "done")


def _archive(path, to):
    """Move the file into a folder without replacing one that is there."""
    to.mkdir(exist_ok=True)
    target, n = to / path.name, 0
    while target.exists():
        n += 1
        target = to / f"{path.stem}-{n}.json"
    path.rename(target)
