"""Run record names: <item>-<UTC time to the microsecond>Z[-run<N>].md. Loaded by path.

A name is never reused (records are created exclusively); the newest record is the one with the
latest time, then the highest run number, never the one that sorts last as text.
"""

import re

STAMP = "%Y%m%dT%H%M%S%fZ"


def pattern(item):
    return re.compile(re.escape(item) + r"-(\d{8}T\d{12}Z)(?:-run(\d+))?\.md")


def latest(runs, item):
    """(path, text) of the item's newest run record, or (None, "") if it has none.
    Raises OSError or ValueError if the folder or a record cannot be read."""
    pat = pattern(item)
    found = []
    for f in runs.iterdir():
        m = pat.fullmatch(f.name)
        if m:
            found.append((m.group(1), int(m.group(2) or 1), f))
    if not found:
        return None, ""
    f = max(found)[2]
    return f, f.read_text(encoding="utf-8")
