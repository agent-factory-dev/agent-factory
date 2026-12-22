"""Triage's rules, without GitHub: which items are near, what the scores are worth, where an Idea goes.

lib/v1/stages/triage.py applies them to the board, `factory triage --dry-run` (lib/v1/cmd/triage.py) to a file.
  near(cfg, new, items, now)               the existing items a model should compare the new one with
  prompt(new, near)                        what the triager session is asked (agents/v1/triager.md and the texts)
  decide(cfg, new, result, items, shown)   the model's scores and judgements -> one Decision
  Value = Impact x Confidence / Effort(Size), with the weights of the site config's `triage` group
An agent's own Idea never goes past Backlog here, whatever its Value: a person moves it to Shaping. The owner's is never merged as a
duplicate, only linked.
The older item survives a merge, so two copies that arrive together cannot be merged into each other.
A Chores ticket is an Idea titled `Chores: <org/repo>` that has a checklist line per nitpick; its Value is the sum of its open lines.
The owner's nitpicks and the agents' go into separate ones, so that no agent's line is built along with the owner's.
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
TOP_IMPACT = 5  # lint: ok the end of the Impact scale
SCALE = (  # for a person who reads scores
    f"Impact, 1 to {TOP_IMPACT}: how much it helps. Confidence: how sure that is. Size, {SIZES[0]} to {SIZES[-1]}: how much work it is."
)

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


def is_on(cfg):
    """Is refinement (triage and shaping) switched on? Also when the config does not say."""
    return cfg["refinement"] != "off"


def is_agents(source):
    """Did an agent have this idea? One without a Source counts as the owner's."""
    return source not in (None, SOURCE.YOU)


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


def route(cfg, value, source):
    if value >= cfg["shape_bar"]:
        return STATE.BACKLOG if is_agents(source) else STATE.SHAPING
    return STATE.PARKED if value < cfg["park_bar"] else STATE.BACKLOG


def explain(cfg, value, source):
    why = f"Value {value:g} (shape bar {cfg['shape_bar']:g}, park bar {cfg['park_bar']:g})"
    if value >= cfg["shape_bar"] and is_agents(source):
        why += f"; an agent's own Idea, so a person moves it to {STATE.SHAPING}"
    return why


def too_big(cfg, size):
    """Is an Idea of this Size under the shape bar even with the best scores? Then only a person can move it to Shaping."""
    best = {"impact": TOP_IMPACT, "confidence": CONFIDENCES[-1], "size": size}
    return bool(size and cfg["triage"]) and value(cfg, best) < cfg["shape_bar"]


def more(confidence, steps=1):
    return CONFIDENCES[min(CONFIDENCES.index(confidence) + steps, len(CONFIDENCES) - 1)]


def _survivor(new, twin, items):
    """The item that takes `new` in, when an agent files it, as a duplicate of `twin`, or None when none may.
    A closed one may not: the same thing reported again can mean it came back. Only a Dropped one takes what agents file again."""
    seen = {new.number}
    while twin.status == STATE.MERGED and twin.number not in seen and twin.into in items:
        seen.add(twin.number)
        twin = items[twin.into]
    if twin.number in seen or twin.status in (STATE.MERGED, STATE.DONE):
        return None
    return twin if twin.status == STATE.DROPPED or not twin.closed else None


def decide(cfg, new, result, items, shown, gained=0):
    """Where `new` goes. `result` is a valid triage-result; a score `new` already has wins over the model's.
    `shown`: the numbers of the items the model was asked about. A judgement about any other changes nothing.
    `gained`: how many duplicates were merged into it before it had a Confidence to raise."""
    judged = {m["number"]: m["judgement"] for m in result["matches"] if m["number"] in shown and m["number"] in items}
    repeats = False  # the owner's, of an item that would take in an agent's: linked, and not one more line in a Chores ticket
    for n in sorted(n for n, j in judged.items() if j == "duplicate"):
        into = _survivor(new, items[n], items)
        repeats = repeats or into is not None
        if into and is_agents(new.source):
            return Decision(STATE.MERGED, f"duplicate of #{n}", into=into, twin=items[n])
    related = sorted(n for n, j in judged.items() if j != "distinct")
    own = new.scores
    scores = {k: result[k] if own[k] is None else own[k] for k in SCORES}
    if own["confidence"] is None:
        scores["confidence"] = more(scores["confidence"], gained)
    v, t = value(cfg, scores), cfg["triage"]
    small = v <= t["nitpick_value"] and SIZES.index(scores["size"]) <= SIZES.index(t["nitpick_size"])
    if small and not repeats and re.fullmatch(_REPO, new.repo or ""):
        return Decision(STATE.MERGED, f"nitpick, Value {v:g}", nitpick=True, related=related, scores=scores, value=v)
    return Decision(route(cfg, v, new.source), explain(cfg, v, new.source), related=related, scores=scores, value=v)


# ---- the Chores ticket ----


def chores_title(repo):
    return f"Chores: {repo}"


def chores_repo(item):
    """The repo whose Chores ticket this is, or None. The title alone does not make one: an Idea may be called that."""
    m = _CHORES.fullmatch(item.title.strip())
    return m[1] if m and _NUMBERED.search(item.text) else None


def takes_lines(item, new):
    """May this Chores ticket get a line for the nitpick `new`? The owner's, until a shaping session has it; an agent's, until a
    person moves it to Shaping, who picked only the lines it had. One whose filing was cut short (no Status) is finished by the nitpick
    it was filed for."""
    if item.closed:
        return False
    if item.status is None:
        return has_line(item.text, new.number)
    if is_agents(item.source) != is_agents(new.source):
        return False
    return item.status in WAITING or (item.status == STATE.SHAPING and not item.worker and not is_agents(new.source))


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
