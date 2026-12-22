"""Load and validate the v1 ontology (core/ontology-v1/*.yaml).

Standard library only. The YAML reader below is a small subset (the prototype's core/ontology.py handles only
two levels, and the v1 files need lists of maps): nested maps by indentation, `- item` lists, lists of maps
(`- key: value` and more keys indented under it), `[a, b]` flow lists of plain words, quoted strings, ints, true/false.
No anchors, no multi-line strings, no `{...}` maps. A ` #` outside quotes starts a comment (quote a value that has one).

An unknown name is an error that lists the known names, never a guess.
"""

import re
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent.parent.parent / "core" / "ontology-v1"
TOPICS = ("objects", "states", "transitions", "timeouts", "blocks", "jobtypes", "human-moves", "sources", "events")
MOVERS = ("code", "human")
USAGE_OUTCOMES = ("wait", "block")
EVENT_FIELDS = ("who", "what", "from", "to", "why", "tokens", "cost", "duration")


class OntologyError(ValueError):
    pass


class UnknownName(OntologyError):
    def __init__(self, kind, name, known):
        self.kind, self.name, self.known = kind, name, sorted(known, key=str)
        super().__init__(f"unknown {kind} {name!r}; known: {', '.join(map(str, self.known))}")


# ---- the YAML subset ----

_KEY = re.compile(r"""^([^\s:"'\[\]{}#-][^:]*?|-[^\s:][^:]*?):(?:\s+(.*))?$""")


def _strip_comment(s):
    q = None
    for i, c in enumerate(s):
        if q:
            q = None if c == q else q
        elif c in "\"'" and (i == 0 or s[i - 1] in " [,"):
            q = c
        elif c == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _scalar(v, where):
    v = v.strip()
    if v[:1] == "{":
        raise OntologyError(f"{where}: {{...}} maps are not supported, write a block map")
    if v[:1] == "[":
        if v[-1:] != "]":
            raise OntologyError(f"{where}: unclosed [")
        inner = v[1:-1].strip()
        return [_scalar(x, where) for x in inner.split(",")] if inner else []
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return {"true": True, "false": False, "null": None, "~": None}.get(v, v)


def parse(text, where="yaml"):
    toks = []
    for n, raw in enumerate(text.split("\n"), 1):
        raw = raw.rstrip("\r")
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise OntologyError(f"{where} line {n}: tab in indentation")
        body = _strip_comment(raw)
        if body.strip():
            toks.append([len(body) - len(body.lstrip(" ")), body.strip(), n])
    if not toks:
        return {}
    value, i = _node(toks, 0, toks[0][0], where)
    if i != len(toks):
        raise OntologyError(f"{where} line {toks[i][2]}: unexpected indentation")
    return value


def _node(toks, i, indent, where):
    return (
        _list(toks, i, indent, where)
        if toks[i][1][0] == "-" and (toks[i][1] == "-" or toks[i][1][1] == " ")
        else _map(toks, i, indent, where)
    )


def _child(toks, i, indent, where):
    """The value of a `key:` with nothing after it: an indented block, or null."""
    if i < len(toks) and toks[i][0] > indent:
        return _node(toks, i, toks[i][0], where)
    return None, i


def _map(toks, i, indent, where):
    out = {}
    while i < len(toks) and toks[i][0] == indent:
        _, text, n = toks[i]
        m = _KEY.match(text)
        if not m or text.startswith("- "):
            raise OntologyError(f"{where} line {n}: expected 'key: value', got {text!r}")
        key, rest = m.group(1).strip(), m.group(2)
        if key in out:
            raise OntologyError(f"{where} line {n}: duplicate key {key!r}")
        i += 1
        if rest is None or rest == "":
            out[key], i = _child(toks, i, indent, where)
        else:
            out[key] = _scalar(rest, f"{where} line {n}")
    if i < len(toks) and toks[i][0] > indent:
        raise OntologyError(f"{where} line {toks[i][2]}: unexpected indentation")
    return out, i


def _list(toks, i, indent, where):
    out = []
    while i < len(toks) and toks[i][0] == indent and toks[i][1][0] == "-" and (toks[i][1] == "-" or toks[i][1][1] == " "):
        _, text, n = toks[i]
        rest = text[1:].lstrip()
        if not rest:
            i += 1
            v, i = _child(toks, i, indent, where)
            out.append(v)
        elif _KEY.match(rest) and rest[0] not in "\"'[":
            toks[i] = [indent + (len(text) - len(rest)), rest, n]  # the first key of a map item sits where the text starts
            v, i = _map(toks, i, toks[i][0], where)
            out.append(v)
        else:
            out.append(_scalar(rest, f"{where} line {n}"))
            i += 1
    return out, i


# ---- the ontology ----


class Ontology:
    def __init__(self, data):
        self.data = data
        self.objects = data["objects"]["objects"]
        self.states = data["states"]["states"]
        self.steps = data["states"].get("steps", {})
        self.transitions = [dict(t, id=str(t["id"])) for t in data["transitions"]["transitions"]]
        self.timeouts = data["timeouts"]["timeouts"]
        self.block_reasons = data["blocks"]["reasons"]
        self.jobtypes = data["jobtypes"]["jobtypes"]
        self.actions = data["jobtypes"]["actions"]
        self.usage_limits = {u["state"]: u for u in data["blocks"]["usage-limit"]}
        self.human_moves = data["human-moves"]["moves"]
        self.invalid_move = data["human-moves"]["invalid-move"]
        self.sources = data["sources"]["sources"]
        self.event_fields = data["events"]["fields"]
        self._pairs = {(t["from"], t["to"], t["mover"]) for t in self.transitions}
        try:
            self.validate()
        except KeyError as e:
            raise OntologyError(f"a file is missing the key {e}") from e

    # names: each raises UnknownName listing the known ones
    def _check(self, kind, name, known):
        if name not in known:
            raise UnknownName(kind, name, known)
        return name

    def state(self, name):
        return self._check("state", name, self.states)

    def jobtype(self, name):
        return self._check("job type", name, self.jobtypes)

    def block_reason(self, name):
        return self._check("block reason", name, self.block_reasons)

    def source(self, name):
        return self._check("source", name, self.sources)

    def object_type(self, name):
        return self._check("object type", name, self.objects)

    def allowed(self, frm, to, mover=None):
        """Is this transition in the table? mover=None: by either mover. Unknown endpoints raise."""
        ends = {**self.states, **self.steps}
        self._check("state", frm, ends)
        self._check("state", to, ends)
        if mover is not None:
            self._check("mover", mover, MOVERS)
            return (frm, to, mover) in self._pairs
        return any((frm, to, m) in self._pairs for m in MOVERS)

    def usage_limit(self, state):
        """What a Claude usage limit does to an item in `state`: {outcome: wait} or {outcome: block, reason, transition}."""
        return self.usage_limits[self._check("state that runs a session", state, self.usage_limits)]

    def move(self, frm, to, mover, via=None):
        """The row for this change, or None when it is not allowed. `via` names a step (Gate) the change goes through: both halves must be rows."""
        if via is not None:
            self._check("step", via, self.steps)
            if not self.allowed(frm, via, mover):
                return None
            frm = via
        if not self.allowed(frm, to, mover):
            return None
        return next(t for t in self.transitions if (t["from"], t["to"], t["mover"]) == (frm, to, mover))

    def validate(self):
        ends = {**self.states, **self.steps}
        ids = set()
        for t in self.transitions:
            if t["id"] in ids:
                raise OntologyError(f"transitions: duplicate id {t['id']}")
            ids.add(t["id"])
            self._check("state", t["from"], ends)
            self._check("state", t["to"], ends)
            self._check("mover", t["mover"], MOVERS)
        for t in self.timeouts:
            self._check("state", t["state"], self.states)
            self._check("state", t["to"], self.states)
            self._check("transition id", str(t["transition"]), ids)
            if "reason" in t:
                self.block_reason(t["reason"])
        for name, mv in self.human_moves.items():
            for tid in mv.get("transitions") or []:
                self._check("transition id", str(tid), ids)  # (37, merge: the human acts on the PR, code writes Done)
        for end in ("mirrored-as", "mirrored-when-merged"):
            self._check("state", self.human_moves["close"][end], self.states)
        self._check("invalid-move action", self.invalid_move["action"], ("revert",))
        by_id = {t["id"]: t for t in self.transitions}
        for name, u in self.usage_limits.items():
            self._check("state", name, self.states)
            if self._check("usage-limit outcome", u["outcome"], USAGE_OUTCOMES) == "block":
                self.block_reason(u["reason"])
                self._check("transition id", str(u["transition"]), ids)
                if by_id[str(u["transition"])]["from"] != name:
                    raise OntologyError(f"blocks: usage-limit {name} names transition {u['transition']}, which does not start there")
        for name, jt in self.jobtypes.items():
            for a in jt["allowed-actions"]:
                self._check("action", a, self.actions)
            if type(jt.get("checker-cases")) is not int or jt["checker-cases"] < 0:
                raise OntologyError(f"jobtypes: {name}.checker-cases must be a number from 0")
        for name in self.block_reasons:
            if name == self.data["blocks"].get("rethink-reason"):
                raise OntologyError(f"blocks: {name} goes to Rethink and is not a Block reason")
        self._check("event field", "who", self.event_fields)
        missing = [f for f in EVENT_FIELDS if f not in self.event_fields]
        if missing:
            raise OntologyError(f"events: missing fields {missing}")


def load(path=DIR):
    path = Path(path)
    data = {}
    for topic in TOPICS:
        f = path / f"{topic}.yaml"
        if not f.is_file():
            raise OntologyError(f"missing ontology file {f}")
        data[topic] = parse(f.read_text(encoding="utf-8"), str(f))
    return Ontology(data)


_default = None


def default():
    global _default
    if _default is None:
        _default = load()
    return _default


def full_name(repo, type, id):
    """`repo.type.id`, the name used in logs and events. The type must be an object type."""
    o = default()
    o.object_type(type)
    if not str(repo).strip() or not str(id).strip():
        raise OntologyError("full_name needs a repo and an id")
    return f"{repo}.{type}.{id}"
