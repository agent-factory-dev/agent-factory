"""Where the state of an area is: <area>/.factory/. Standard library only.

An area is the folder of one repository the factory works in, under <factory home>/v1/areas/; delivery/session.py makes it. Its state
folder .factory/ holds: id (random) and path, config/ (the settings and login of its sessions), work/ (the clones), shell/ (and
shell/tmp), locks/, archive/. This module says where the state is (state()), which folders it has (DIRS) and how
bin/factory-login finds an area (find()).
"""

import os
import re
from pathlib import Path

STATE = ".factory"
DIRS = ("config", "inbox", "items", "locks", "work", "shell", "shell/tmp", "archive", "gh")


class NotArea(Exception):
    """The folder is not an area (no .factory/id), or no area holds the current folder."""


def state(area):
    """<area>/.factory: what other modules call site_dir."""
    return Path(area) / STATE


def is_area(p):
    return (state(p) / "id").is_file()


def label(area):
    """The area's name in messages: its folder name, made plain. Not unique."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(area).name).strip("-_")
    return (name or "area")[:63]


def find(arg=None):
    """The area (its real path) named by `arg`, else the one holding the current folder (nearest first).
    NotArea if there is none: the caller exits 2."""
    if arg is not None:
        p = Path(arg).resolve()
        if not is_area(p):
            raise NotArea(f"{arg} is not an area (no {STATE}/id in it)")
        return p
    here = Path.cwd().resolve()
    for p in (here, *here.parents):  # the nearest folder with .factory or .git decides
        if os.path.lexists(state(p)):
            if is_area(p):
                return p
            raise NotArea(f"{p} has a {STATE} that is not a finished area")
        if os.path.lexists(p / ".git"):
            raise NotArea(f"{p} is a git repo but not an area: give the area's path")
    raise NotArea(f"no area holds {here}: give the area's path")
