"""Run record names: <item>-<UTC time to the microsecond>Z[-run<N>].md. Loaded by path.

A name is never reused (records are created exclusively); the newest record is the one with the
latest time, then the highest run number, never the one that sorts last as text.
"""

import json
import re
from pathlib import Path

STAMP = "%Y%m%dT%H%M%S%fZ"


def pattern(item):
    return re.compile(re.escape(item) + r"-(\d{8}T\d{12}Z)(?:-run(\d+))?\.md")


def sidecar(path):
    """The machine-readable twin of a run record: <record>.json, written only by the factory.
    Every decision (approve, resume, budget) reads this, never the markdown, which holds agent text."""
    return path.with_suffix(".json")


def read_state(path):
    """The sidecar's dict, or None if the record has no sidecar (older records: not approvable).
    Raises ValueError if the sidecar exists but is not a JSON object."""
    side = sidecar(path)
    if not side.is_file():
        return None
    data = json.loads(side.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{side.name} is not a JSON object")  # noqa: TRY004
    return data


def latest(runs, item):
    """(path, state) of the item's newest run record: state is its sidecar dict, or None if the record
    has no sidecar. (None, None) if the item has no record. Raises OSError or ValueError if the
    folder or a sidecar cannot be read."""
    pat = pattern(item)
    found = []
    for f in runs.iterdir():
        m = pat.fullmatch(f.name)
        if m:
            found.append((m.group(1), int(m.group(2) or 1), f))
    if not found:
        return None, None
    f = max(found)[2]
    return f, read_state(f)


def held_for_approval(state, tip):
    """True only if the sidecar says: held for approval on exactly this passed commit."""
    return bool(state) and state.get("held_reason") == "needs-approval" and state.get("passed_sha") == tip


def dropped_current(site_dir, item, arg=None):
    """True if a person dropped the item (<site>/archive/dropped/<item>-<stamp>/dropped.json, a sidecar the
    factory wrote) and no run record of it is newer. A run record newer than the drop means a person
    re-added the item and it ran again. An `arg` that is a file in <site>/inbox/ is a person's re-add: not
    dropped. Anything unreadable counts as dropped (fails closed)."""
    if arg and Path(arg).is_file() and Path(arg).resolve().parent == (site_dir / "inbox").resolve():
        return False
    base = site_dir / "archive" / "dropped"
    pat = re.compile(re.escape(item) + r"-(\d{8}T\d{12}Z)")
    try:
        stamps = (
            [m.group(1) for d in base.iterdir() if (m := pat.fullmatch(d.name)) and (d / "dropped.json").is_file()] if base.is_dir() else []
        )
        if not stamps:
            return False
        newest = max(stamps)
        runs = site_dir / "runs"
        recs = pattern(item)
        return not any((m := recs.fullmatch(f.name)) and m.group(1) > newest for f in runs.iterdir())
    except OSError:
        return True
