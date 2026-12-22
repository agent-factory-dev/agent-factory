"""Metrics from the event log (lib/v1/events.py) and nothing else, so the dashboard, `factory summary` and the weekly page
count the same way and need no GitHub.

Three things a Status change does not say are events of their own, written by lib/v1/stages/weekly.py:
  JOB_TYPE   `why` is the ticket's job type
  PR         `why` is "org/repo#number title" of the PR that closed the ticket; empty when there was none
  STUCK      `why` says how long the item has been in its working state; once per stay
"""

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from lib.v1 import events, ontology
from lib.v1.boardbuild import views
from lib.v1.contracts import REVERT, STATE, USAGE_LIMIT, about_item, key, parse_ref, read_events, when

JOB_TYPE, PR, STUCK = "job-type", "merged-pr", "stuck"
UNKNOWN = "not known"
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WEEK = timedelta(weeks=1)

_ont = ontology.default()
_views = ontology.parse(views.FILE.read_text(encoding="utf-8"), str(views.FILE))["views"]
WORKING = tuple(_views["Stuck"]["status"])  # the states the board's Stuck view watches
SESSIONS = (STATE.BUILDING, STATE.CHECKING)  # a Claude session works all through these; Shaping is also a queue
_KINDS = {name.lower(): name for name in _ont.jobtypes}  # work.idea.7 is an Idea; work.ticket.7 does not say
# contracts.send_back's words when the last round is used up, now and in older event logs
_OVER = re.compile(r"\bit needed \d+ fix(?:es)?, and the most allowed is \d+|\bround \d+ of at most \d+")


@dataclass
class Item:
    name: str
    job_type: str = None
    ask_type: bool = False  # shaped or claimed since its job type was last written down
    claimed: bool = False
    pr: str = None  # org/repo#number; "" when it had none; None when not written down yet
    title: str = ""
    rounds: list = field(default_factory=list)  # when each send-back was
    stays: list = field(default_factory=list)  # [state, entered, left or None], in order
    spent: list = field(default_factory=list)  # (when, tokens, cost)
    stuck: str = None  # in its present stay

    @property
    def state(self):
        return self.stays[-1][0] if self.stays else None

    @property
    def since(self):
        return self.stays[-1][1] if self.stays else None

    @property
    def kind(self):
        return self.job_type or _KINDS.get(self.name.rsplit(".", 2)[1], UNKNOWN)


def read():
    return read_events(events.path())[0]


def is_move(e):
    """Did an item change state? Not an undone human move: the item never left its state."""
    return about_item(e) and e["to"] in _ont.states and e.get("what") != REVERT


def _num(v):
    return v if isinstance(v, int | float) and not isinstance(v, bool) else 0


def replay(log):
    """{(repo, number): Item} after these events."""
    items = {}
    for e in log:
        if not about_item(e):
            continue
        it = items.setdefault(key(e["item"]), Item(e["item"]))
        it.name, at, what, why = e["item"], when(e["ts"]), e.get("what"), str(e.get("why") or "")
        if what == JOB_TYPE:
            it.job_type, it.ask_type = why, False
        elif what == PR:
            it.pr, _, it.title = why.partition(" ")
        elif what == STUCK:
            it.stuck = why
        elif is_move(e):
            _move(it, e, at, why)
        if e.get("tokens") or e.get("cost"):
            it.spent.append((at, _num(e.get("tokens")), _num(e.get("cost"))))
    return items


def _move(it, e, at, why):
    to = e["to"]
    if to == STATE.SENT_BACK or (to == STATE.BLOCKED and _OVER.search(why)):
        it.rounds.append(at)
    if to == STATE.TAKEN:
        it.claimed = True
    if (to == STATE.TAKEN and it.job_type is None) or (to == STATE.READY and e["from"] == STATE.SHAPING):
        it.ask_type = True
    if to != it.state:  # a failed Ready gate goes from Shaping to Shaping: the same stay
        if it.stays:
            it.stays[-1][2] = at
        it.stays.append([to, at, None])
        it.stuck = None


def week(cfg, now):
    """(start, end) of the last full reporting week: 7 days, to the last `digest_weekday` at `digest_time`, local time."""
    local = now.astimezone().replace(tzinfo=None)
    back = (local.weekday() - DAYS.index(cfg["digest_weekday"])) % len(DAYS)
    day = local.date() - timedelta(days=back)
    if datetime.combine(day, time.fromisoformat(cfg["digest_time"])) > local:
        day -= WEEK
    return week_to(cfg, day)


def week_to(cfg, day):
    """(start, end) of the reporting week that ends on this date."""
    end = datetime.combine(day, time.fromisoformat(cfg["digest_time"]))
    return (end - WEEK).astimezone(), end.astimezone()


def results(log, start, end):
    """The metrics of the time from `start` up to `end`, as plain data.

    A ticket counts in the period it ended in, a stay in the period it was left in, tokens and cost when they were reported."""
    # what is only known later about a ticket (its job type, its PR) still belongs to the period
    items = replay(e for e in log if when(e["ts"]) < end or e.get("what") in (JOB_TYPE, PR)).values()

    def within(t):
        return t is not None and start <= t < end

    ended = [it for it in items if it.claimed and within(it.since)]
    done = [it for it in ended if it.state == STATE.DONE]
    dropped = [it for it in ended if it.state == STATE.DROPPED]
    stays, kinds = {}, {}
    for it in items:
        row = {"done": int(it in done), "rounds": sum(map(within, it.rounds)), "tokens": 0, "cost": 0, "session_seconds": 0}
        for state, entered, left in it.stays:
            if within(left):
                seconds = max(0, int((left - entered).total_seconds()))
                stays.setdefault(state, []).append(seconds)
                row["session_seconds"] += seconds if state in SESSIONS else 0
        for at, tokens, cost in it.spent:
            if within(at):
                row["tokens"] += tokens
                row["cost"] += cost
        if any(row.values()):
            kinds.setdefault(it.kind, Counter()).update(row)
    whats = Counter(e.get("what") for e in log if within(when(e["ts"])))
    return {
        "done": [{"item": it.name, "job_type": it.kind, "pr": it.pr or "", "title": it.title, "rounds": len(it.rounds)} for it in done],
        "dropped": len(dropped),
        "merge_rate": len(done) / len(done + dropped) if ended and done + dropped else None,
        "rounds_per_done": sum(len(it.rounds) for it in done) / len(done) if done else None,
        "stuck": whats[STUCK],
        "usage_limits": whats[USAGE_LIMIT],
        "job_types": [{"job_type": k, **kinds[k]} for k in sorted(kinds)],
        "states": [
            {"state": s, "times": len(stays[s]), "median_seconds": int(statistics.median(stays[s])), "longest_seconds": max(stays[s])}
            for s in _ont.states
            if s in stays
        ],
    }


def working(log, now):
    """The items in a working state now, longest there first."""
    rows = [
        {
            "item": it.name,
            "job_type": it.kind,
            "state": it.state,
            "seconds": max(0, int((now - it.since).total_seconds())),
            "stuck": it.stuck is not None,
        }
        for it in replay(log).values()
        if it.state in WORKING
    ]
    return sorted(rows, key=lambda r: -r["seconds"])


def last_week(now):
    """What the dashboard shows: the results of the last 7 days and the items being worked. None when there is no event yet."""
    log = read()
    return {"results": results(log, now - WEEK, now), "working": working(log, now)} if log else None


# ---- the words ----


def span(seconds):
    hours, minutes = divmod(timedelta(seconds=seconds) // timedelta(minutes=1), 60)  # lint: ok minutes in an hour
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _count(n, one):
    return f"{n} {one}{'' if n == 1 else 's'}"


def markdown(res, only_repo=None):
    """The results as text. `only_repo`: for a public page, which names no PR of another repo (it may be private)."""
    done = res["done"]
    lines = [f"{_count(len(done), 'ticket')} done, {res['dropped']} dropped."]
    if res["merge_rate"] is not None:
        lines.append(f"Merge rate: {res['merge_rate']:.0%}.")
    if done:
        lines.append(f"Rounds of fixes per done ticket: {res['rounds_per_done']:.1f}.")
    lines.append(f"Stuck: {_count(res['stuck'], 'time')}. Claude usage limit reached: {_count(res['usage_limits'], 'time')}.")
    out = [" ".join(lines)]
    if done:
        shown = [d for d in done if d["pr"] and (only_repo is None or parse_ref(d["pr"])[0].lower() == only_repo.lower())]
        out.append("\n".join(_done_line(d) for d in shown))
        if len(shown) < len(done):
            out.append(f"{len(done) - len(shown)} more without a PR to show here.")
    if res["job_types"]:
        rows = [
            (r["job_type"], r["done"], r["rounds"], f"{r['tokens']:,}", f"${r['cost']:.2f}", span(r["session_seconds"]))
            for r in res["job_types"]
        ]
        out.append(_table(("Job type", STATE.DONE, "Rounds", "Tokens", "Cost", "Session time"), rows))
    if res["states"]:
        rows = [(r["state"], r["times"], span(r["median_seconds"]), span(r["longest_seconds"])) for r in res["states"]]
        out.append(_table(("Time in state", "Times", "Median", "Longest"), rows))
    return "\n\n".join(filter(None, out)) + "\n"


def _done_line(d):
    repo, number = parse_ref(d["pr"])
    title = re.sub(r"([\\`*_\[\]<>|])", r"\\\1", d["title"])
    rounds = f", {_count(d['rounds'], 'round')} of fixes" if d["rounds"] else ""
    return f"- [{repo.split('/')[1]}#{number}](https://github.com/{repo}/pull/{number}) {title} ({d['job_type']}{rounds})"


def _table(head, rows):
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in lines)
