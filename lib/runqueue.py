"""The queue runner: `site-run <area> --all` (item 22). Loaded by path from bin/site-run; stdlib only.

--all takes the area's queue lock (lib/area.py run_lock) before it changes anything, then each pass: sends again
the alerts left "sending" (lib/notify.py retry_pending), lets held usage-limit items whose reset has passed and
needs-login items run again (release_due), and runs ONE item as its own `site-run <area>` (that run picks an
unfinished item whose lock is free, else the oldest inbox file: item 21's rules skip held, dropped and locked
items). It stops with the child's exit status on anything but done (0) or held (1), and exits 0 when nothing
runnable is left (or a run changed nothing). An area waiting out a usage limit runs nothing and exits 5; an area
over its items_per_day for today leaves the inbox where it is and exits 7 (over_budget). A site file changed since it
was approved (item 27b): a plain run holds the next item `site-file-changed` (and tells the owner); once one item is
held so, --all takes nothing more and exits 1 (the inbox waits for the approval). --all never releases such an item:
after site-approve, a person runs it by name. The child inherits the queue lock's file, so a killed --all does not free
the lock while its child still runs.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

LOGIN, USAGE, BUSY, OVER = 3, 5, 6, 7  # exit statuses (bin/site-run's doc)
SESSION_HOLDS = ("usage-limit", "needs-login")  # held by the session's own error, not by a person's question


def due(d, now, unstamp):
    """True if a held journal (dict) may run again by itself: needs-login (the run is how a login is checked), or a
    usage limit whose reset (resume_after) has passed. Anything unreadable stays held (fail closed)."""
    if d.get("state") != "held" or d.get("held_reason") not in SESSION_HOLDS:
        return False
    if d.get("held_reason") == "needs-login":
        return True
    at = unstamp(d.get("resume_after"))
    return at is not None and at <= now


def unhold(j, now_text):
    """A session hold ends: the item is stopped at its stage (the next run redoes it; session_hold did not count a try)."""
    j.set(state="stopped", released=f"{j.get('held_reason')} {now_text}", held_reason="")


def _journals(site_dir, journal):
    for h in sorted(Path(site_dir).glob("items/*/")):
        if os.path.lexists(h / "drop.json"):
            continue
        try:
            d = journal.read(h)
        except ValueError:
            continue
        if d is not None:
            yield h, d


def release_due(site_dir, journal, lock, unstamp, now=None):
    """Unhold every item that is due (see due), each under its own item lock (a locked one is skipped). Returns the ids."""
    now, out = time.time() if now is None else now, []
    for h, d in _journals(site_dir, journal):
        if not due(d, now, unstamp):
            continue
        try:
            fh = lock.acquire(site_dir, h.name)
        except (lock.Locked, ValueError):
            continue
        try:
            j = journal.Journal.load(h)  # read again under the lock
            if due(j.d, now, unstamp):
                unhold(j, journal.now())
                out.append(h.name)
        except ValueError:
            pass
        finally:
            fh.close()
    return out


def waiting_limit(site_dir, journal, unstamp, now=None):
    """(item, reset text) of an item held usage-limit whose reset is still ahead, else None: the area's plan is used
    up, so no other item is started until then (it would hit the same limit)."""
    now = time.time() if now is None else now
    for h, d in _journals(site_dir, journal):
        if d.get("state") == "held" and d.get("held_reason") == "usage-limit":
            at = unstamp(d.get("resume_after"))
            if at is None or at > now:
                return h.name, str(d.get("resume_after") or "unknown")
    return None


def limit_gate(site_dir, journal, lock, unstamp):
    """A plain run's usage-limit gate: releases what is due (release_due: past a usage limit's reset; needs-login),
    then None, or why nothing may start (an item is held usage-limit until a reset still ahead: waiting_limit)."""
    release_due(site_dir, journal, lock, unstamp)
    wait = waiting_limit(site_dir, journal, unstamp)
    if not wait:
        return None
    where = Path(site_dir).parent
    return (f"{wait[0]} is held usage-limit until {wait[1]}: nothing runs before then. Run  site-run {where} --all  "
            f"after it (or  site-run {where} {wait[0]}  to try it now)")  # fmt: skip


def take_unfinished(site_dir, items, journal, lock):
    """(id, its lock) of the first unfinished item whose lock is free and that is still there (not dropped), else None."""
    for item in items.unfinished(site_dir, journal):
        try:
            fh = lock.acquire(site_dir, item)
        except lock.Locked:
            continue
        h = items.home(site_dir, item)  # a drop may have started (or finished) between the listing and the lock
        if os.path.lexists(h / "drop.json") or not os.path.lexists(h / "item.md"):
            fh.close()
            continue
        return item, fh
    return None


def runnable(site_dir, items, journal, lock):
    """What a run could take now: unfinished items whose lock is free, then inbox files (names only)."""
    out = []
    for item in items.unfinished(site_dir, journal):
        try:
            lock.acquire(site_dir, item).close()
        except (lock.Locked, ValueError):
            continue
        out.append(f"items/{item}")
    return out + [f"inbox/{f.name}" for f in items.inbox_files(site_dir)]


def login_episode(j):
    """True if the item comes back from a needs-login hold not yet ended by a session that got through: its alert
    marker is kept, so the same hold again is not told again (one alert per needs-login episode)."""
    return str(j.get("released") or "").startswith("needs-login")


def logged_in(j, notify):
    """A session got through: the needs-login episode is over, so a later needs-login hold is told again."""
    if j is not None and login_episode(j):
        j.set(released="")
        notify.clear(j.home)


def over_budget(site_dir, journal, per_day):
    """None if a new inbox item may start today; else why not (the day's items_per_day is used up, or the count cannot
    be read: fail closed). The inbox file is not taken, so it waits for tomorrow instead of being held."""
    if per_day is None:
        return None
    wait = f"the inbox waits; run site-run {Path(site_dir).parent} --all tomorrow"
    try:
        n = journal.counted_today(site_dir)
    except ValueError as e:
        return f"over budget for today (the count cannot be read: {e}): {wait}"
    return None if n < per_day else f"over budget for today ({n} items): {wait}"


def session_hold(run, site, site_dir, e, claude_result):
    """bin/site-run: a session ended on a usage limit or with no login: held (the next run after the reset, or after a login, redoes
    the stage; a session hold is not a try). Returns exit status 5 or 3."""
    run.j.set(tries=max(0, int(run.j.get("tries") or 0) - 1))
    if hasattr(e, "reset"):
        at = e.reset if e.reset is not None else time.time() + claude_result.BACKOFF_MINUTES * 60
        run.until = claude_result.stamp(at)
        run.j.set(resume_after=run.until)
        how = "its reset time" if e.reset is not None else f"no reset time was given: {claude_result.BACKOFF_MINUTES} minutes"
        run.hold("usage-limit", f"the plan's usage limit was hit; it may run again after {run.until} ({how})")
        print(
            f"site-run: usage limit. Run  site-run {site} --all  after {run.until} (UTC); nothing more runs before then.", file=sys.stderr
        )
        return USAGE
    run.hold("needs-login", "the area is not logged in")
    print(f"site-run: the area {site} is not logged in. Log in, then run the queue again:\n"
          f"  CLAUDE_CONFIG_DIR={site_dir / 'config'} claude    # then type /login\n  site-run {site} --all", file=sys.stderr)  # fmt: skip
    return LOGIN


def waiting_site_file(site_dir, journal, site_changed):
    """An item held site-file-changed while the site file is still not the approved one, else None: nothing more is
    taken. site_changed() is lib/sitefile.py current(); if it refuses, the child run refuses too (exit 2, the queue stops)."""
    try:
        why = site_changed()[2]
    except Exception:  # noqa: BLE001  never approved or unreadable: the child says why and exits 2
        return None
    if why:
        for h, d in _journals(site_dir, journal):
            if d.get("state") == "held" and d.get("held_reason") == "site-file-changed":
                return h.name
    return None


def run_all(where, site_dir, child, *, area, notify, journal, lock, items, unstamp, site_changed):
    """`site-run <area> --all`. child: the argv of one plain run of this area. Returns the exit status."""
    try:
        held_lock = area.run_lock(where)
    except area.Busy as e:
        print(f"site-run: {e}", file=sys.stderr)
        return BUSY
    try:
        before, n = None, 0
        while True:
            notify.retry_pending(site_dir, area.label(where))
            release_due(site_dir, journal, lock, unstamp)
            wait = waiting_limit(site_dir, journal, unstamp)
            if wait:
                print(f"site-run: {wait[0]} is held usage-limit until {wait[1]}: nothing more runs before then. "
                      f"Run  site-run {where} --all  after it", file=sys.stderr)  # fmt: skip
                return USAGE
            if held := waiting_site_file(site_dir, journal, site_changed):
                print(f"site-run --all: {held} is held site-file-changed: nothing more is taken until a person approves the "
                      f"site file (site-approve {where} --site-file), then runs it:  site-run {where} {held}", file=sys.stderr)  # fmt: skip
                return 1
            todo = runnable(site_dir, items, journal, lock)
            if not todo or todo == before:
                print(f"site-run --all: nothing runnable left in {where} ({n} run(s))")
                return 0
            before, n = todo, n + 1
            rc = subprocess.run(child, check=False, pass_fds=(held_lock.fileno(),)).returncode  # the lock outlives a kill of this one
            if rc not in (0, 1):
                print(f"site-run --all: stopped after {n} run(s): the last run exited {rc}", file=sys.stderr)
                return rc
    finally:
        held_lock.close()
