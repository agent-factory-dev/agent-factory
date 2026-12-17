"""An item's journal: <site>/items/<id>/journal.json, the factory's own state of one item. Loaded by path.

Only the factory writes it, whole, to a temp file renamed over the old one (a reader sees the old or the
new). site-run writes it before each stage, so a kill at any point leaves the stage to redo
(docs/item-home.md). Agent text never goes in it. Also here: the budget count (from journals) and
the stage time limit.
"""

import contextlib
import json
import os
import secrets
import signal
import subprocess
from datetime import UTC, datetime
from pathlib import Path

UNFINISHED = ("running", "stopped")  # the rest (held, done, migrated) never run again by themselves
MAX_TRIES = 3  # a stage started this often without ending is held stuck


def now():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def today():
    return datetime.now(UTC).strftime("%Y%m%d")


def read(home):
    """The journal dict of the item home, or None if it has none. ValueError if it cannot be read."""
    p = Path(home) / "journal.json"
    if not os.path.lexists(p):
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:  # UnicodeDecodeError is a ValueError
        raise ValueError(f"the journal of {Path(home).name} cannot be read: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"the journal of {Path(home).name} is not a JSON object")  # noqa: TRY004
    return data


def save(home, data):
    """Atomic: temp file, fsync, rename. Signals that stop a stage wait until the write is whole."""
    p = Path(home) / "journal.json"
    tmp = p.with_name(f".journal.{secrets.token_hex(6)}.tmp")
    old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    try:
        with tmp.open("x", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)
        signal.pthread_sigmask(signal.SIG_SETMASK, old)


def new(item, came_from):
    return {"item": item, "state": "running", "stage": "queued", "started": now(), "attempt": 0, "tries": 0,
            "pid": os.getpid(), "child": None, "budget_day": None, "taken": now(), "from": came_from}  # fmt: skip


class TooManyTries(Exception):
    pass


def _lstart(pid):
    """The start time ps gives for pid, or '' if it is not running (a reused pid has another start time)."""
    try:
        r = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


class Journal:
    """One item's journal, kept in memory and saved on every change."""

    def __init__(self, home, data):
        self.home, self.d = Path(home), data

    @classmethod
    def load(cls, home):
        data = read(home)
        if data is None:
            raise ValueError(f"{Path(home).name} has no journal")
        return cls(home, data)

    def get(self, key, default=None):
        return self.d.get(key, default)

    def set(self, **kw):
        self.d.update(kw)
        save(self.home, self.d)

    def begin(self, stage, attempt=None):
        """Before a stage starts. A stage that is started again (after a kill or a stop) counts a try;
        more than MAX_TRIES raises TooManyTries (the item is held stuck)."""
        attempt = self.d.get("attempt", 0) if attempt is None else attempt
        same = self.d.get("stage") == stage and self.d.get("attempt") == attempt and self.d.get("state") in UNFINISHED
        tries = int(self.d.get("tries") or 0) + 1 if same else 1
        if tries > MAX_TRIES:
            raise TooManyTries(f"stage {stage} was started {MAX_TRIES} times and never finished (killed or stopped each time)")
        self.set(stage=stage, attempt=attempt, state="running", started=now(), tries=tries, pid=os.getpid(), child=None)

    def child(self, pid):
        """Remember the process group a stage started, so a resume can stop it if site-run was killed."""
        self.set(child={"pid": pid, "started": _lstart(pid)})

    def reap(self):
        """Kill the recorded child's process group if it is still the same process (same start time)."""
        c = self.d.get("child") or {}
        if c.get("pid") and c.get("started") and _lstart(c["pid"]) == c["started"]:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(int(c["pid"]), signal.SIGKILL)
        if c:
            self.set(child=None)

    def end(self, state, **kw):
        self.set(state=state, pid=None, child=None, ended=now(), **kw)


def counted_today(site_dir):
    """Items that passed the budget gate today (UTC): journals in items/ and archive/dropped/ whose
    budget_day is today. A killed run counts (the day is written before any Claude call); a resumed one
    is not counted again. ValueError if a journal cannot be read (the caller holds the item)."""
    site_dir, n, day = Path(site_dir), 0, today()
    for p in [*site_dir.glob("items/*/journal.json"), *site_dir.glob("archive/dropped/*/*/journal.json")]:
        d = read(p.parent)
        if d and d.get("budget_day") == day:
            n += 1
    return n


class TimeLimit(BaseException):  # not an Exception: no handler meant for errors may swallow it
    pass


@contextlib.contextmanager
def limit(minutes, stage):
    """Raise TimeLimit in the main thread when the stage runs longer than `minutes`. Whatever is running
    then (a session, a sandboxed command) is in its own process group and is killed by its own cleanup."""

    def fire(*_):
        raise TimeLimit(f"time limit: {stage} ran over {minutes:g} minute(s)")

    old = signal.signal(signal.SIGALRM, fire)
    signal.setitimer(signal.ITIMER_REAL, max(float(minutes) * 60, 0.01))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
