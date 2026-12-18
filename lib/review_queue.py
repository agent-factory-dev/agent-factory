"""What is waiting on a person, and the scores per site (item 23). Loaded by path; stdlib only; read only.

ONE reader of the factory's state for the dashboard: site_dirs() says which area's state it reads (the area
holding the current folder, lib/area.py: nothing lists areas), site_state() reads it from its item homes
(journal.json, runs/*.json sidecars; docs/item-home.md). Nothing here parses a file
itself: the journal is read by lib/journal.py, a sidecar by lib/records.py. Agent text is never read: an item's
title, a record's markdown and an outcome sentence stay where they are; what comes out is ids, fixed words
and numbers. A file that cannot be read is listed as UNREADABLE (never hidden, never counted as fine).
Open proposals (item 25) come from lib/proposals.py peek() (read only): a row each with its id, kind word and count, never the
blocked text or the suggestion (those stay quoted in the proposal file; site-proposals shows them).
"""

import importlib.util
import itertools
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

DAYS = 7
APPROVAL = "needs-approval"  # the one held reason with its own notifier state and command
UNREADABLE = "unreadable — check"
PROPOSAL_ROWS = 20  # open proposals shown one by one; the rest as one "+N more" row


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_rq_{name}", Path(__file__).resolve().parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


journal, records, notify, area = _load("journal"), _load("records"), _load("notify"), _load("area")
proposals, stages = _load("proposals"), _load("stages")


def site_dirs():
    """[(the area's label, its .factory folder)] for the area holding the current folder; [] outside any area."""
    try:
        where = area.find()
    except (area.NotArea, OSError):
        return []
    return [(area.label(where), area.state(where))]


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


def _row(site, item, reason, state, file="", until=""):
    """A row: the reason and the command, both from the notifier's one Event (a name that is not plain shows as ?)."""
    name = lambda v: v if notify.NAME.fullmatch(v) else "?"
    cmd = notify.Event(name(site), name(item), state, reason, file, until).next_command()
    return {"site": site, "item": item, "reason": reason, "command": cmd}


def _waiting_row(site, item, h, j, side):
    """One row for a held item: the reason (a word) and the exact command to run."""
    reason = _word(j.get("held_reason") or "none")
    state = "held" if reason != APPROVAL else reason
    last = str(side[-1].get("outcome", "")) if side else ""
    if reason == "stuck" and last.startswith("held: time limit:"):  # a prefix the factory itself writes
        reason, state = "time-limit", "time-limit"
    rec = notify.latest_record(h)
    return _row(site, item, reason, state, f"runs/{rec}" if rec else "", str(j.get("resume_after") or ""))


def _proposal_rows(site, site_dir):
    """(rows, how many are open): a row per open proposal (at most PROPOSAL_ROWS, then one "+N more" row): its id, its
    kind and count (fixed words and a number), the command. Unreadable files: one row."""
    try:
        found, bad = proposals.peek(site_dir)
    except OSError:
        found, bad = [], ["proposals"]
    rows = [{"site": site, "item": "proposals", "reason": UNREADABLE, "command": "in the area folder: site-proposals"}] if bad else []
    for p in found[:PROPOSAL_ROWS]:
        pid, kind, n = str(p["id"]), p["kind"], p.get("count")
        n = n if isinstance(n, int) and not isinstance(n, bool) else "?"
        rows.append({"site": site, "item": pid if proposals.PID.fullmatch(pid) else "?", "reason": f"proposal: {kind}, seen {n}",
                     "command": f"in the area folder: site-proposals {pid if proposals.PID.fullmatch(pid) else ''}".rstrip()})  # fmt: skip
    if len(found) > PROPOSAL_ROWS:
        rows.append({"site": site, "item": "proposals", "reason": f"proposal: +{len(found) - PROPOSAL_ROWS} more",
                     "command": "in the area folder: site-proposals"})  # fmt: skip
    return rows, len(found)


def site_state(site, site_dir, now=None):
    """({'waiting': [...], 'unreadable': [...], 'scores': {...}}) for one site, from its item homes."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=DAYS)
    waiting, unreadable, done = [], [], []
    lanes = {"queued": [], "building": [], "checking": [], "done": []}  # ids only, for the Discord board (lib/board.py)
    finished = []
    try:
        lanes["queued"] = sorted(f[:-3] for f in os.listdir(Path(site_dir) / "inbox") if f.endswith(".md") and not f.startswith("."))
    except OSError:
        pass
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
        if j.get("state") in ("running", "stopped"):
            stage = str(j.get("stage") or "").split("/")[0]  # an area's stage shows under the core stage it refines (24b)
            lanes["checking" if stage in ("checking-item", "checking-work") else "queued" if stage == "queued" else "building"].append(item)
        elif j.get("state") == "done":
            finished.append((str(j.get("ended") or ""), item))
        if j.get("state") == "held":
            waiting.append(_waiting_row(site, item, h, j, side))
        elif j.get("state") == "done" and not bad:
            ended = _time(j.get("ended"))
            if ended is not None and ended >= since:
                done.append((h, j, side))
    lanes["done"] = [i for _, i in sorted(finished, reverse=True)]  # newest first
    prows, nprops = _proposal_rows(site, site_dir)
    words = notify.area_words(site_dir)  # display only (item 24a)
    return {
        "waiting": waiting,
        "unreadable": unreadable,
        "scores": _scores(done),
        "lanes": lanes,
        "proposals": prows,
        "proposals_open": nprops,
        "notify_problems": notify.problems(site_dir),
        "words": words,
        "stages": stages.shown(site_dir),  # the area's own stages under their core stage, display only (item 24b)
    }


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
    """{'waiting': [...], 'scores': {site: scores}, 'unreadable': [...], 'notify_problems': [...], 'words': {area id:
    {core term: area word}}, 'stages': {area id: {core stage: [its added stages]}}} for the area (site_dirs).
    notify_problems: alerts that could not be sent (lib/notify.py problem), newest last, so a failure is never silent.
    Words and stages are kept per area, by its id (the key its events carry; two areas may share a label), so one area's
    words are never shown for another; an area whose id cannot be read shows the core words."""
    waiting, scores, unreadable, problems, words, added = [], {}, [], [], {}, {}
    for name, d in site_dirs():
        s = site_state(name, d, now)
        try:
            words[area.key(d.parent)] = s["words"]
            added[area.key(d.parent)] = s["stages"]
        except (OSError, ValueError):
            pass
        waiting += s["waiting"] + s["proposals"]
        scores[name] = s["scores"]
        unreadable += [f"{name}/{i}" for i in s["unreadable"]]
        problems += [{"site": name, **p} for p in s["notify_problems"]]
    return {"waiting": waiting, "scores": scores, "unreadable": unreadable, "notify_problems": problems, "words": words, "stages": added}
