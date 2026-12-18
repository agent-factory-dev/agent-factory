"""The item home: <site>/items/<id>/ holds everything about one taken item (docs/item-home.md). Loaded by path.

inbox/ only receives new files from people. take() gives a file an id that is not in use (a clash gets
<name>-2, -3, ...; nothing is refused or overwritten) and moves it to items/<id>/item.md. migrate() moves
an older site (inbox/taken/, runs/, drops/) into items/ and archives the old folders. Nothing here deletes.
"""

import json
import os
import re
import shutil
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

PLAIN = re.compile(r"[^A-Za-z0-9_.-]")


def home(site_dir, item):
    return Path(site_dir) / "items" / item


def old_layout(site_dir):
    """True while the site still has folders of the layout before item 21 (site-new migrates them)."""
    return any(os.path.lexists(Path(site_dir) / p) for p in ("inbox/taken", "runs", "drops"))


def plain(name):
    """A plain id from a file name: anything but letters, digits, - _ . becomes -; then made a valid git ref
    component (lib/lock.py valid): no ".." (becomes -), no leading or trailing dot, no ".lock" at the end."""
    out = re.sub(r"\.\.+", "-", PLAIN.sub("-", name))[:100].strip(".")
    return out[:-5] + "-lock" if out.endswith(".lock") else out or "item"


def in_use(site_dir, item, ref_exists):
    return any(os.path.lexists(p) for p in (home(site_dir, item), Path(site_dir) / "archive" / "dropped" / item)) or ref_exists(item)


def stateless(site_dir, item, ref_exists):
    """True if the item has no state at all: its home holds only item.md and refs/factory/<id> does not exist (killed
    right after the take, before the journal). Only then is a missing journal a queued item; else it is held stuck."""
    return {p.name for p in home(site_dir, item).iterdir()} <= {"item.md"} and not ref_exists(item)


def inbox_files(site_dir):
    """New files in inbox/, oldest first (by time, then name). Links and folders are not items."""
    inbox = Path(site_dir) / "inbox"
    files = [f for f in inbox.glob("*.md") if f.is_file() and not f.is_symlink()] if inbox.is_dir() else []
    return sorted(files, key=lambda f: (f.stat().st_mtime, f.name))


def take(site_dir, src, lock, ref_exists, journal):
    """Give `src` an id and make its home. Returns (id, the id's lock, the name asked for).
    A file in inbox/ is moved (one rename); a file named from elsewhere is copied (a person's file stays)."""
    want, n = plain(Path(src).stem), 1
    while True:
        item = want if n == 1 else f"{want}-{n}"
        n += 1
        if in_use(site_dir, item, ref_exists):
            continue
        try:
            fh = lock.acquire(site_dir, item)
        except lock.Locked:
            continue
        if in_use(site_dir, item, ref_exists):  # taken while we waited for the lock
            fh.close()
            continue
        break
    h = home(site_dir, item)
    h.parent.mkdir(exist_ok=True)
    h.mkdir()  # claims the id; killed after this: an empty folder, ignored
    inbox = (Path(site_dir) / "inbox").resolve()
    if Path(src).resolve().parent == inbox:
        os.rename(src, h / "item.md")
        came = f"inbox/{Path(src).name}"
    else:
        shutil.copyfile(src, h / "item.md")
        came = str(src)
    journal.save(h, journal.new(item, came))
    return item, fh, Path(src).stem


def unfinished(site_dir, journal):
    """Ids of items to resume, oldest first: a journal still running or stopped, or an item.md with no
    journal (killed right after the take). Items being dropped (drop.json) are left to site-drop.
    An unreadable journal is listed too: the runner holds it stuck instead of skipping it forever."""
    out = []
    for h in sorted(Path(site_dir).glob("items/*/")):
        if os.path.lexists(h / "drop.json") or not os.path.lexists(h / "item.md"):
            continue
        try:
            d = journal.read(h)
        except ValueError:
            d = {"state": "running", "started": ""}
        if d is None or d.get("state") in journal.UNFINISHED:
            out.append(((d or {}).get("started", ""), h.name))
    return [i for _, i in sorted(out)]


def overdue(site_dir, hours):
    """Inbox files older than `hours`: written once each (name and time) to <site>/notify-outbox.jsonl
    for the notifier (item 20). Returns lines to show."""
    now, lines = datetime.now(UTC).timestamp(), []
    box = Path(site_dir) / "notify-outbox.jsonl"
    try:
        seen = {(e.get("file"), e.get("mtime")) for e in map(json.loads, box.read_text(encoding="utf-8").splitlines())}
    except (OSError, ValueError, AttributeError):
        seen = set()
    for f in inbox_files(site_dir):
        mt = f.stat().st_mtime
        age = (now - mt) / 3600
        if age <= hours:
            continue
        lines.append(f"{f.name} has waited {age:.0f} hours in inbox/ (wait_hours: {hours:g})")
        if (f.name, mt) not in seen:
            with box.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "waiting",
                                     "file": f.name, "mtime": mt, "hours": round(age, 1), "sent": False}) + "\n")  # fmt: skip
    return lines


def remove_tree(path):
    """Delete a throwaway folder a builder wrote in (it may have chmod'ed things); never raises. A folder it could not
    enter is opened up (chmod) and the tree removed again; what still cannot be removed is left."""

    def fix(func, p, _exc):
        try:  # open up the folder and the entry; retry only the calls that take just a path (not os.open, os.scandir)
            for q in (os.path.dirname(p), p):  # never through a link: an agent's link must not change a file outside
                if not os.path.islink(q):
                    os.chmod(q, 0o700, follow_symlinks=False)
            if func in (os.rmdir, os.unlink, os.remove):
                func(p)
        except Exception:  # noqa: BLE001, S110  never raises: the second pass below, else the folder stays
            pass

    try:
        if os.path.islink(path):
            os.unlink(path)
        else:
            for _ in range(2):  # the first pass may only have opened up unreadable folders
                if os.path.lexists(path):
                    shutil.rmtree(path, **({"onexc": fix} if sys.version_info >= (3, 12) else {"onerror": fix}))
    except Exception:  # noqa: BLE001, S110
        pass


def archive_work(work, runs, item):
    """Archive a work clone to runs/<item>-work.tar.gz (-2, -3 ... if that exists) so a person can look.
    Returns the archive's name, or '' if there was nothing to archive or it failed."""
    if not os.path.isdir(work) or os.path.islink(work):
        return ""
    runs.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        dest = runs / (f"{item}-work.tar.gz" if n == 1 else f"{item}-work-{n}.tar.gz")
        try:
            with dest.open("xb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
                tar.add(work, arcname=item)
            return dest.name
        except FileExistsError:
            n += 1
        except (OSError, tarfile.TarError) as e:
            print(f"could not archive the work clone: {e}", file=sys.stderr)
            return ""


# ---------------------------------------------------------------- migration from the layout before item 21

OLD_NAMES = [  # files of an item in the old runs/ (run and check records, clone archives, approval marker)
    (re.compile(r"(?P<id>.+)-\d{8}T\d{12}Z(?:-run\d+)?\.(?:md|json)"), "runs"),
    (re.compile(r"(?P<id>.+)-check-\d{8}T\d{6}Z(?:-\d+)?\.(?:md|json)"), "runs"),
    (re.compile(r"(?P<id>.+)-work(?:-\d+)?\.tar\.gz"), "runs"),
    (re.compile(r"(?P<id>.+)\.approved"), "approved"),
]


def _old_files(site_dir, valid):
    """(file, id, name in the home) for every file of the old layout that belongs to an item."""
    out = []
    taken = site_dir / "inbox" / "taken"
    for f in sorted(taken.glob("*.md")) if taken.is_dir() else []:
        if valid(f.stem) and f.is_file():
            out.append((f, f.stem, "item.md"))
    for folder, pats in ((site_dir / "runs", OLD_NAMES), (site_dir / "work", OLD_NAMES[2:3])):  # work/: old clone archives
        for f in sorted(folder.iterdir()) if folder.is_dir() else []:
            m = next((m for p, _ in pats if (m := p.fullmatch(f.name))), None)
            if m and valid(m.group("id")) and f.is_file() and not f.is_symlink():
                out.append((f, m.group("id"), "approved" if f.name.endswith(".approved") else f"runs/{f.name}"))
    return out


def _migrated_journal(h, item, records):
    """The journal of a migrated item, from its newest run sidecar: held (reason, passed sha) or done;
    otherwise `migrated` (never resumed by itself)."""
    d = {"item": item, "state": "migrated", "stage": "queued", "started": "", "attempt": 0, "tries": 0, "pid": None,
         "child": None, "budget_day": None, "taken": "", "from": "migrated from the layout before item 21"}  # fmt: skip
    try:
        _, st = records.latest(h / "runs", item) if (h / "runs").is_dir() else (None, None)
    except (OSError, ValueError):
        st = None
    if st and st.get("outcome_kind") in ("held", "done"):
        d.update(state=st["outcome_kind"], held_reason=st.get("held_reason", ""), passed_sha=st.get("passed_sha", ""),
                 kind=st.get("kind", ""), stage="finish-export" if st.get("finish") == "export" else "finish-merge")  # fmt: skip
    return d


def migrate(site_dir, valid, records, journal):
    """Move an older site into items/ (safe to rerun: each move is a rename, a name already there is skipped
    and left for the archive). Returns what was done, as lines."""
    site_dir, done = Path(site_dir), []
    if not old_layout(site_dir):
        return done
    for f, item, name in _old_files(site_dir, valid):
        dest = home(site_dir, item) / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(dest):
            os.rename(f, dest)
    for h in sorted(site_dir.glob("items/*/")):
        if journal.read(h) is None:
            journal.save(h, _migrated_journal(h, h.name, records))
            done.append(f"items/{h.name}")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    arch = site_dir / "archive" / f"layout-{stamp}"
    for rel, name in (("inbox/taken", "inbox-taken"), ("runs", "runs"), ("drops", "drops")):
        if os.path.lexists(site_dir / rel):
            arch.mkdir(parents=True, exist_ok=True)
            os.rename(site_dir / rel, arch / name)
    if arch.is_dir():
        done.append(f"old layout archived in {arch.relative_to(site_dir)}")
    return done
