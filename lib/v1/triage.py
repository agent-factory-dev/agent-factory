"""Triage's rules, without GitHub: which items are near, what the scores are worth, where an Idea goes.

lib/v1/stages/triage.py applies them to the board, `factory triage --dry-run` (lib/v1/cmd/triage.py) to a file.
  near(cfg, new, items, now)               the existing items a model should compare the new one with
  prompt(new, near)                        what the triager session is asked (agents/v1/triager.md and the texts)
  decide(cfg, new, result, items, gained)  the model's scores and judgements -> one Decision
  Value = Impact x Confidence / Effort(Size), with the weights of the site config's `triage` group
The older item survives a merge, so two copies that arrive together cannot be merged into each other.
A Chores ticket is an Idea titled `Chores: <org/repo>` that has a checklist line per nitpick; its Value is the sum of its open lines.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from lib.v1.contracts import CONFIDENCE, CONFIDENCES, IMPACT, SIZE, SIZES, SOURCE, STATE, when

ROLE = "triager"
BRIEF = Path(__file__).resolve().parent.parent.parent / "agents" / "v1" / "triager.md"
SCORES = {"impact": IMPACT, "confidence": CONFIDENCE, "size": SIZE}  # key in the model's answer -> issue field
WAITING = (STATE.INBOX, STATE.BACKLOG, STATE.PARKED)  # the states triage owns

_TAGS = re.compile(r"^\s*(\[[^\]]*\]\s*)+")  # [audit] in front of a title says who found it, not what it is
_HIDDEN = re.compile(r"<!--.*?-->", re.DOTALL)  # marks that code left in the body
_HEADING = re.compile(r"^#+ .*$", re.MULTILINE)
_STOP = {"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "when", "with"}  # fmt: skip
_REPO = r"[\w.-]+/[\w.-]+"
_CHORES = re.compile(rf"Chores: ({_REPO})")
_LINE = re.compile(r"^- \[ \] .*\(#(\d+), Value (\d+(?:\.\d+)?)\)\s*$", re.MULTILINE)
_NUMBERED = re.compile(r"^- \[[ xX]\] .*\(#\d+, Value ", re.MULTILINE)
_ANY_LINE = re.compile(r"^- \[[ xX]\] .*$", re.MULTILINE)


@dataclass
class Item:
    """An issue as triage sees it."""

    number: int
    title: str
    text: str = ""
    name: str = None  # repo.type.number
    status: str = None
    repo: str = None  # Target repo
    worker: str = None  # who holds it now
    source: str = None
    fields: dict = field(default_factory=dict)  # its issue fields, by name; one that is not set is absent
    updated: str = None  # ISO times
    closed: str = None
    closed_as: str = None
    into: int = None  # Merged: the item it went into

    @property
    def plain(self):
        return _HIDDEN.sub("", self.text).strip()

    @property
    def scores(self):
        return {k: self.fields.get(f) for k, f in SCORES.items()}


@dataclass
class Decision:
    to: str  # the Status
    why: str
    into: Item = None  # a duplicate: the item that survives
    twin: Item = None  # the item it was judged a duplicate of (`into`, or one that was itself merged into `into`)
    nitpick: bool = False
    related: list = field(default_factory=list)  # issue numbers
    scores: dict = None
    value: float = None


# ---- near items ----


def _trigrams(text):
    words = (w for w in re.findall(r"[a-z0-9]+", _HEADING.sub(" ", text).lower()) if w not in _STOP)
    s = f" {' '.join(words)} "
    return {s[i : i + 3] for i in range(len(s) - 2)}


def _jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0


def similarity(a, b):
    """0 to 1: shared letter triples of the titles, or of the whole texts when those are more alike."""
    ta, tb = (_TAGS.sub("", i.title) for i in (a, b))
    return max(_jaccard(_trigrams(ta), _trigrams(tb)), _jaccard(_trigrams(f"{ta} {a.plain}"), _trigrams(f"{tb} {b.plain}")))


def near(cfg, new, items, now):
    """The older items most like `new`, best first. Closed ones count for a while; a merged one only while its line waits in a
    Chores ticket (every other merged item has a survivor that is in the list itself)."""
    t = cfg["triage"]
    folded = {n for i in items.values() if chores_repo(i) and not i.closed for n in chores_lines(i.text)}
    found = []
    for i in items.values():
        if i.number >= new.number or chores_repo(i) or (i.status == STATE.MERGED and i.number not in folded):
            continue
        if i.closed and i.status != STATE.MERGED and (now - when(i.closed)).total_seconds() > t["near_closed_seconds"]:
            continue
        alike = similarity(new, i)
        if alike >= t["near_similarity"]:
            found.append((-alike, i.number))
    return [items[n] for _, n in sorted(found)[: t["near_count"]]]


def prompt(new, near):
    show = lambda i: {"number": i.number, "title": i.title, "repo": i.repo, "text": i.plain}
    data = {"new": show(new), "existing": [show(i) for i in near]}
    return f"{BRIEF.read_text(encoding='utf-8')}\n{json.dumps(data, indent=1, ensure_ascii=False)}\n"


# ---- Value and route ----


def value(cfg, scores):
    """Impact x Confidence / Effort(Size), or None while a score is missing."""
    if any(scores[k] is None for k in SCORES):
        return None
    t = cfg["triage"]
    return round(scores["impact"] * t["confidence_weight"][scores["confidence"]] / t["effort"][scores["size"]], 2)


def route(cfg, value):
    if value >= cfg["shape_bar"]:
        return STATE.SHAPING
    return STATE.PARKED if value < cfg["park_bar"] else STATE.BACKLOG


def explain(cfg, value):
    return f"Value {value:g} (shape bar {cfg['shape_bar']:g}, park bar {cfg['park_bar']:g})"


def more(confidence, steps=1):
    return CONFIDENCES[min(CONFIDENCES.index(confidence) + steps, len(CONFIDENCES) - 1)]


def _may_match(cfg, new, i):
    """Could the model have been shown this item? A number it made up, or was talked into by a text, changes nothing.
    `near` itself cannot tell: a shown item may have been merged while the session ran."""
    return i is not None and i.number < new.number and not chores_repo(i) and similarity(new, i) >= cfg["triage"]["near_similarity"]


def _survivor(new, twin, items):
    """The item that takes `new` in when it is a duplicate of `twin`, or None when none may.
    A closed one may not: the same thing reported again can mean it came back. Only a Dropped one takes what agents file again, but not
    what the owner asks for again."""
    seen = {new.number}
    while twin.status == STATE.MERGED and twin.number not in seen and twin.into in items:
        seen.add(twin.number)
        twin = items[twin.into]
    if twin.number in seen or twin.status in (STATE.MERGED, STATE.DONE):
        return None
    if twin.status == STATE.DROPPED:
        return None if new.source in (None, SOURCE.YOU) else twin
    return None if twin.closed else twin


def decide(cfg, new, result, items, gained=0):
    """Where `new` goes. `result` is a valid triage-result; a score `new` already has wins over the model's.
    `gained`: how many duplicates were merged into it before it had a Confidence to raise."""
    judged = {m["number"]: m["judgement"] for m in result["matches"] if _may_match(cfg, new, items.get(m["number"]))}
    for n in sorted(n for n, j in judged.items() if j == "duplicate"):
        into = _survivor(new, items[n], items)
        if into:
            return Decision(STATE.MERGED, f"duplicate of #{n}", into=into, twin=items[n])
    related = sorted(n for n, j in judged.items() if j != "distinct")
    own = new.scores
    scores = {k: result[k] if own[k] is None else own[k] for k in SCORES}
    if own["confidence"] is None:
        scores["confidence"] = more(scores["confidence"], gained)
    v, t = value(cfg, scores), cfg["triage"]
    if re.fullmatch(_REPO, new.repo or "") and v <= t["nitpick_value"] and SIZES.index(scores["size"]) <= SIZES.index(t["nitpick_size"]):
        return Decision(STATE.MERGED, f"nitpick, Value {v:g}", nitpick=True, related=related, scores=scores, value=v)
    return Decision(route(cfg, v), explain(cfg, v), related=related, scores=scores, value=v)


# ---- the Chores ticket ----


def chores_title(repo):
    return f"Chores: {repo}"


def chores_repo(item):
    """The repo whose Chores ticket this is, or None. The title alone does not make one: an Idea may be called that."""
    m = _CHORES.fullmatch(item.title.strip())
    return m[1] if m and _NUMBERED.search(item.text) else None


def takes_lines(item):
    """May this Chores ticket get another line? Until a shaping session has it."""
    return not item.closed and (item.status in (None, *WAITING) or (item.status == STATE.SHAPING and not item.worker))


def chores_line(item, value):
    return f"- [ ] {' '.join(item.title.split())} (#{item.number}, Value {value:g})"


def chores_lines(text):
    """{issue number: Value} of the lines not ticked yet."""
    return {int(n): float(v) for n, v in _LINE.findall(text.replace("\r", ""))}


def chores_value(text):
    return round(sum(chores_lines(text).values()), 2)


def has_line(text, number):
    return f"(#{number}, Value " in text


def add_line(text, line):
    """The body with one more line, after the last checklist line."""
    text = text.replace("\r", "")
    last = None
    for last in _ANY_LINE.finditer(text):
        pass
    if last is None:
        return f"{text.rstrip()}\n\n{line}\n"
    return f"{text[: last.end()]}\n{line}{text[last.end() :]}"
