"""What is waiting on a person, and the scores per site (item 23). Loaded by path; stdlib only; read only.

ONE reader of the factory's state for the dashboard: sites_dir() says where the sites are, site_state()
reads one site from its item homes (journal.json, runs/*.json sidecars; docs/item-home.md). Item 27a moves
the state into each area's own folder: only sites_dir() and site_dirs() change. Nothing here parses a file
itself: the journal is read by lib/journal.py, a sidecar by lib/records.py. Agent text is never read: an item's
title, a record's markdown and an outcome sentence stay where they are; what comes out is ids, fixed words
and numbers. A file that cannot be read is listed as UNREADABLE (never hidden, never counted as fine).
"""

import importlib.util
import itertools
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

DAYS = 7
APPROVAL = "needs-approval"  # the one held reason with its own notifier state and command
UNREADABLE = "unreadable — check"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_rq_{name}", Path(__file__).resolve().parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


journal, records, notify = _load("journal"), _load("records"), _load("notify")


def sites_dir():
    """The one place that says where the sites' state is (item 27a: each area's own .factory/ replaces it)."""
    return notify.home() / "sites"


def site_dirs():
    """(name, folder) of every site, by name. The template folder (leading underscore) is not a site."""
    base = sites_dir()
    try:
        return sorted((p.name, p) for p in base.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
    except OSError:
        return []


def _time(text):
    try:
        t = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _sidecars(h):
    """The item's run sidecars, oldest first: (list of dicts, names of the files that could not be read)."""
    out, bad = [], []
    runs = h / "runs"
    try:
        names = sorted(f for f in os.listdir(runs) if f.endswith(".json") and not f.startswith("."))
    except FileNotFoundError:
        return out, bad
    except OSError:
        return out, ["runs"]
    pat = records.pattern(h.name)
    for name in names:
        md = name[: -len(".json")] + ".md"
        if not pat.fullmatch(md):
            continue  # not a run record of this item (an item-check record, a stray file)
        try:
            st = records.read_state(runs / md)
        except (OSError, ValueError):
            bad.append(f"runs/{name}")
            continue
        if st is not None:
            out.append(st)
    out.sort(key=lambda s: str(s.get("started", "")))
    return out, bad


def _word(v):
    return v if isinstance(v, str) and notify.WORD.fullmatch(v) else "?"


def _row(site, item, reason, state, file=""):
    """A row: the reason and the command, both from the notifier's one Event (a name that is not plain shows as ?)."""
    name = lambda v: v if notify.NAME.fullmatch(v) else "?"
    cmd = notify.Event(name(site), name(item), state, reason, file).next_command()
    return {"site": site, "item": item, "reason": reason, "command": cmd}


def _waiting_row(site, item, h, j, side):
    """One row for a held item: the reason (a word) and the exact command to run."""
    reason = _word(j.get("held_reason") or "none")
    state = "held" if reason != APPROVAL else reason
    last = str(side[-1].get("outcome", "")) if side else ""
    if reason == "stuck" and last.startswith("held: time limit:"):  # a prefix the factory itself writes
        reason, state = "time-limit", "time-limit"
    rec = notify.latest_record(h)
    return _row(site, item, reason, state, f"runs/{rec}" if rec else "")


def site_state(site, site_dir, now=None):
    """({'waiting': [...], 'unreadable': [...], 'scores': {...}}) for one site, from its item homes."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=DAYS)
    waiting, unreadable, done = [], [], []
    for h in sorted(Path(site_dir).glob("items/*/")):
        item = h.name
        try:
            j = journal.read(h)
        except ValueError:
            unreadable.append(item)
            waiting.append(_row(site, item, UNREADABLE, "unreadable", "journal.json"))
            continue
        if j is None:
            continue
        side, bad = _sidecars(h)
        if bad:
            unreadable.append(item)
            waiting.append(_row(site, item, UNREADABLE, "unreadable", bad[0]))
        if j.get("state") == "held":
            waiting.append(_waiting_row(site, item, h, j, side))
        elif j.get("state") == "done" and not bad:
            ended = _time(j.get("ended"))
            if ended is not None and ended >= since:
                done.append((h, j, side))
    return {"waiting": waiting, "unreadable": unreadable, "scores": _scores(done)}


def _avg(xs):
    return round(sum(xs) / len(xs), 1) if xs else None


def _scores(done):
    """Per done item (ended in the last 7 days), from its journal and sidecars:
    clean = no held record, no resumed record, no send-back (journal attempt - 1);
    inbox wait = item.md's time (kept by the move from inbox/) to the journal's taken time;
    held wait = a held record's end to the next record's start; tokens = the sum over the item's records."""
    n, clean, sb, tokens, inbox, held = len(done), 0, 0, 0, [], []
    for h, j, side in done:
        sends = max(0, int(j.get("attempt") or 1) - 1) if isinstance(j.get("attempt"), (int, float)) else 0
        helped = any(s.get("outcome_kind") == "held" or s.get("resumed") for s in side)
        clean += 0 if helped or sends else 1
        sb += sends
        tokens += sum(s["tokens"] for s in side if isinstance(s.get("tokens"), (int, float)) and not isinstance(s["tokens"], bool))
        taken = _time(j.get("taken"))
        try:
            arrived = datetime.fromtimestamp((h / "item.md").stat().st_mtime, UTC)
        except OSError:
            arrived = None
        if taken and arrived:
            inbox.append(max(0.0, (taken - arrived).total_seconds() / 60))
        for a, b in itertools.pairwise(side):
            if a.get("outcome_kind") == "held" and (e := _time(a.get("ended"))) and (s := _time(b.get("started"))):
                held.append(max(0.0, (s - e).total_seconds() / 60))
    return {
        "done": n,
        "done_without_help_pct": round(100 * clean / n) if n else None,
        "send_backs_per_done": round(sb / n, 2) if n else None,
        "inbox_wait_min": _avg(inbox),
        "held_wait_min": _avg(held),
        "tokens_per_done": round(tokens / n) if n else None,
    }


def read_all(now=None):
    """{'waiting': [...], 'scores': {site: scores}, 'unreadable': [...]} for every site."""
    waiting, scores, unreadable = [], {}, []
    for name, d in site_dirs():
        s = site_state(name, d, now)
        waiting += s["waiting"]
        scores[name] = s["scores"]
        unreadable += [f"{name}/{i}" for i in s["unreadable"]]
    return {"waiting": waiting, "scores": scores, "unreadable": unreadable}
