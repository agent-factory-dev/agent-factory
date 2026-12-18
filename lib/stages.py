"""An area's own stages (## Stages in factory.md, item 24b): their order in a run, a person's approval of one, and
what the dashboard and board show. Loaded by path; standard library only. Takes a lib/recipe.py Recipe (never raw text).

Order of one attempt: building, the stages after building, checking-work, the stages after checking-work, in the
file's order. The core stages are always there and always in that order (lib/recipe.py refuses anything else).
Each step's name in the journal is its key: a core stage, or '<core stage>/<name>' for an added one.

A person stage holds the item `needs-stage`. `site-approve <area> <item> --stage` writes <item home>/stage-approved
("approved sha: <tip>", "stage: <key>"); the next `site-run <area> <item>` checks it against the journal (the same
stage, the same commit), notes the pass in the journal (stages_ok: "<key> <sha>"), and keeps the file as
stage-approved-used-<time> (never deleted). A file for another stage or commit is kept as stage-approved-stale-<time>
and the item is held again. A new commit (after a send-back) needs a new approval.
"""

import json
import os
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path

MARKER = "stage-approved"
SHOWN = "stages.json"  # <area>/.factory/stages.json: [{name, after, role}], display only
NAME = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,39}")
CORE = ("building", "checking-work")
RESUMABLE = (("held", "site-file-changed"), ("held", "needs-stage"))  # held items `site-run <area> <item>` runs again


def steps(recipe):
    """[(key, Stage or None)] for one attempt, in order. Core steps have None."""
    added = getattr(recipe, "stages", ()) if recipe else ()
    out = []
    for core in CORE:
        out.append((core, None))
        out += [(s.key, s) for s in added if s.after == core]
    return out


def resume_at(order, stage, tip, same_file=True):
    """Index in `order` to start a resumed attempt at. The journal's stage if it is there and the attempt started under
    the site file in force now; else (a stage added, removed or moved since) right after building: everything after it
    is judged again on the same commit. No commit: building (or checking-work for a stage past it, which sends back an
    empty change). A build that did not end is always redone."""
    keys = [k for k, _ in order]
    if stage == "building":
        return 0
    if not tip:
        return keys.index("checking-work") if stage in keys else 0
    return keys.index(stage) if stage in keys and same_file else 1


def waiting(j, item_home, recipe):
    """A held needs-stage item with no approval written, at a stage the site file still has: site-run refuses it with the
    command. A stage since removed is not waited for (the run goes on: resume_at)."""
    return ((j.get("state"), j.get("held_reason")) == ("held", "needs-stage") and not os.path.lexists(Path(item_home) / MARKER)
            and j.get("stage") in dict(steps(recipe)))  # fmt: skip


def unused(item_home):
    """At done: an approval never used (its stage was removed) is kept as stage-approved-unused-<time>, never deleted."""
    p = Path(item_home) / MARKER
    if os.path.lexists(p):
        os.rename(p, p.with_name(f"{MARKER}-unused-{_stamp()}"))


def _stamp():
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def write_marker(item_home, key, tip):
    """site-approve: a person approves the stage the item is held at, on this commit. Never over an existing file."""
    fd = os.open(Path(item_home) / MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"approved sha: {tip}\nstage: {key}\napproved at: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}\n")


def _read_marker(p):
    """(sha, key) from a stage-approved file, or None if it does not look exactly right."""
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    m = re.fullmatch(r"approved sha: ([0-9a-f]{40})\nstage: ([a-z-]+/[A-Za-z0-9-]+)\napproved at: [0-9TZ:-]+\n", text)
    return (m.group(1), m.group(2)) if m else None


def person_ok(j, item_home, key, tip):
    """Has a person approved stage `key` on commit `tip`? The journal (factory-written) first, then the marker. A matching
    marker is noted in the journal BEFORE it is kept aside (a kill between the two is safe to rerun)."""
    done = list(j.get("stages_ok") or [])
    if f"{key} {tip}" in done:
        p = Path(item_home) / MARKER
        if p.is_file() and not os.path.islink(p) and _read_marker(p) == (tip, key):
            os.rename(p, p.with_name(f"{MARKER}-used-{_stamp()}"))
        return True
    p = Path(item_home) / MARKER
    if not os.path.lexists(p):
        return False
    if not p.is_file() or os.path.islink(p) or _read_marker(p) != (tip, key):
        os.rename(p, p.with_name(f"{MARKER}-stale-{_stamp()}"))  # for another stage or commit: kept, never used
        return False
    j.set(stages_ok=[*done, f"{key} {tip}"])
    os.rename(p, p.with_name(f"{MARKER}-used-{_stamp()}"))
    return True


def save(site_dir, recipe):
    """Write the area's stages (from the approved site file) for the dashboard and the board: atomic. Display only:
    a failure never fails a run."""
    rows = [{"name": s.name, "after": s.after, "role": s.role} for s in getattr(recipe, "stages", ())]
    tmp = Path(site_dir) / f".{SHOWN}.{secrets.token_hex(4)}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rows, fh)
        os.replace(tmp, Path(site_dir) / SHOWN)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def shown(site_dir):
    """The one reader of stages.json: {core stage: ["<name> (<role>)", ...]}, only rows that look right; {} if it is
    missing or cannot be read. Never raises."""
    try:
        rows = json.loads((Path(site_dir) / SHOWN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("after") in CORE and r.get("role") in ("agent", "person") and NAME.fullmatch(str(r.get("name"))):
            out.setdefault(r["after"], []).append(f"{r['name']} ({r['role']})")
    return out
