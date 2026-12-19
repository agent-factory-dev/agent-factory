"""Paths whose change makes an approval red whatever the level, with that part of the diff shown first (site-approve).
Loaded by path; stdlib only. One list per finish step, so other rules (dependency files) are one more line here.

push-pr: `.github/**` (pushing a branch runs the repo's CI with its secrets before anyone reviewed the change).
"""

import importlib.util
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location("denypaths", Path(__file__).resolve().parent / "denypaths.py")
denypaths = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(denypaths)

FORCED = {"push-pr": (".github/**",)}


def globs(finish):
    """The forced-red globs for an area whose finish step is `finish` (None: not known, so every list applies)."""
    if finish is None:
        return tuple(g for gs in FORCED.values() for g in gs)
    return FORCED.get(finish, ())


def forced(paths, finish):
    """The changed paths that make the approval red and are shown first."""
    gs = globs(finish)
    return [p for p in paths if any(denypaths.matches(g, p) for g in gs)]


TRIGGERS = re.compile(r"(?<![A-Za-z0-9_-])(?:push|pull_request(?:_target)?)(?![A-Za-z0-9-])")
ON_KEY = re.compile(r"""^(?:on|"on"|'on')[ \t]*:(.*)$""")


def runs_on_push(text):
    """A GitHub workflow file whose top-level `on:` names push, pull_request or pull_request_target. A simple read, not a
    YAML parser: True when unsure (no `on:` found), so the owner is told too often rather than too rarely."""
    lines = text.splitlines()
    for k, line in enumerate(lines):
        m = ON_KEY.match(line)
        if not m:
            continue
        block = [m.group(1).split("#")[0]]
        for nxt in lines[k + 1 :]:
            if nxt.strip() and not nxt[0].isspace() and not nxt.lstrip().startswith("#"):
                break  # the next top-level key
            block.append(nxt.split("#")[0])
        return bool(TRIGGERS.search("\n".join(block)))
    return True
