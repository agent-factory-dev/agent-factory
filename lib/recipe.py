"""The one parser for an area's site file, factory.md (the recipe and its `settings:`). Standard library only; load by path.

Every script that reads the site file for a decision (recipe-check, item-check, site-run, factory-config,
lib/kinds.py) calls load() and nothing else reads the raw text. The text always comes from the trusted repo's
main (lib/sitefile.py), never from a working tree. Strict: anything odd raises RecipeError.
"""

import importlib.util
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

_spec = importlib.util.spec_from_file_location("ontology", Path(__file__).resolve().parent.parent / "core" / "ontology.py")
ontology = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ontology)

FRONT_KEYS = ("site", "version", "words", "approvals", "budget", "keeps_working", "settings")
SETTING = re.compile(r"[a-z_]+(\.[a-z_-]+)?")  # send_backs, models.builder, stage_minutes.checking-item


class RecipeError(ValueError):
    """The recipe is not well formed; the message is one plain line."""


@dataclass(frozen=True)
class Kind:
    name: str
    checks: str
    for_line: str
    text: str


@dataclass(frozen=True)
class Recipe:
    text: str  # the raw text as read (what is hashed and shown to agents)
    site: str
    version: str
    words: dict = field(default_factory=dict)  # core word -> site word (may be '' if the recipe left it empty)
    approvals: dict = field(default_factory=dict)  # action -> level, as written
    items_per_day: int | None = None
    keeps_working: list = field(default_factory=list)
    kinds: dict = field(default_factory=dict)  # name -> Kind
    extra_rules: str = ""
    settings: dict = field(default_factory=dict)  # setting -> value, as written (bin/factory-config checks the values)


def _check_chars(text):
    """Refuse every character a person reading the file or its diff in a terminal may not see as it is: anything not
    printable but tab (C0 and C1 controls, DEL, a lone \\r, bidi and other format characters, zero-width characters,
    U+2028/U+2029 and every other line or paragraph separator, private-use and unassigned code points), and a line
    whose first non-space character is a combining mark (it draws over the diff marker). Only \\n ends a line; a \\r
    just before it is allowed."""
    for n, ln in enumerate(text.split("\n"), 1):
        ln = ln.removesuffix("\r")
        if m := next((c for c in ln if c != "\t" and not c.isprintable()), None):
            raise RecipeError(f"line {n}: a control, format or invisible character (U+{ord(m):04X}) is not allowed in factory.md")
        first = ln.lstrip(" \t")[:1]
        if first and unicodedata.category(first).startswith("M"):
            raise RecipeError(f"line {n}: a line may not start with a combining mark (U+{ord(first):04X}): it draws over what is before it")


_HEAD = re.compile(r"^(#{1,6})(?!#)[ \t]*(.*?)[ \t]*$")
_CHECKS = re.compile(r"^[-*]\s*Checks:[ \t]*(.*)$")
_LABEL = re.compile(r"^[-*]\s*[A-Za-z ]+:")


def _lines(body):
    """[(is_fenced, text)] for the body. Refuses an unclosed comment or code fence, and a stray --- line."""
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    if "<!--" in body:
        raise RecipeError("an HTML comment (<!--) is never closed")
    out, fence = [], None
    for raw in body.split("\n"):
        mark = raw.strip()[:3]
        if fence is None and mark in ("```", "~~~"):
            fence = mark
            out.append((True, raw))
        elif fence is not None:
            out.append((True, raw))
            if raw.strip().startswith(fence):
                fence = None
        else:
            if raw.rstrip() == "---":
                raise RecipeError("a second --- line below the front matter (only one front matter block is allowed)")
            out.append((False, raw))
    if fence is not None:
        raise RecipeError("a code fence (```) is never closed")
    return out


def _sections(lines):
    """({level-2 title: [lines]}, {kind name: [lines]}). A heading of level 1 or 2 ends a section; ### starts a kind."""
    sections, kinds, cur, kind = {}, {}, None, None
    for fenced, ln in lines:
        m = None if fenced else _HEAD.match(ln)
        if m and len(m.group(1)) <= 2:
            kind = None
            if len(m.group(1)) == 2:
                cur = m.group(2)
                if cur in ("Kinds of work", "Extra rules") and cur in sections:
                    raise RecipeError(f"the recipe has more than one '## {cur}' section")
                sections[cur] = []
            else:
                cur = None
        elif m and len(m.group(1)) == 3 and cur == "Kinds of work":
            name = m.group(2)
            if not name:
                raise RecipeError("a '###' kind heading has no name")
            if name.lower() in {k.lower() for k in kinds}:
                raise RecipeError(f"kind {name!r} appears twice (names are compared without regard to case)")
            kind = kinds[name] = []
        elif kind is not None:
            kind.append((fenced, ln))
        elif cur is not None:
            sections[cur].append(ln)
    return sections, kinds


def _kind(name, lines):
    checks, for_line, in_checks = [], "", False
    for fenced, ln in lines:
        m = None if fenced else _CHECKS.match(ln)
        if m:
            in_checks = True
            checks.append(m.group(1))
        elif in_checks and not fenced and _LABEL.match(ln):
            in_checks = False
        elif in_checks:
            checks.append(ln)
        if not fenced and not for_line and (f := re.match(r"^[-*]\s*For:[ \t]*(.*)$", ln)):
            for_line = f.group(1).strip()
    text = "\n".join(ln for _, ln in lines)
    checks = "\n".join(checks).strip()
    if not re.search(r"[^\W\d_]", checks):
        raise RecipeError(f"kind {name!r}: no Checks (add a '- Checks:' line with words saying what the checker looks at)")
    return Kind(name, checks, for_line, text)


def _front(lines):
    """(front matter lines, body text). The first line must be '---'; the next '---' line closes it."""
    if not lines or lines[0].rstrip() != "---":
        raise RecipeError("factory.md has no front matter (a --- block with site: and version:)")
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            return lines[1:i], "\n".join(lines[i + 1 :])
    raise RecipeError("the front matter is not closed (no second --- line)")


def load(text):
    """Parse a recipe once. Returns a Recipe or raises RecipeError."""
    if text.startswith("\ufeff"):
        raise RecipeError("factory.md starts with a byte order mark (BOM): save it as plain UTF-8")
    _check_chars(text)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    front, body = _front(lines)
    for ln in front:
        if ln.lstrip().startswith("##"):
            raise RecipeError(f"a heading inside the front matter: {ln.strip()!r} (kinds go below the closing ---)")
    try:
        fm = ontology.parse("\n".join(front), "recipe front matter")
    except ValueError as e:
        raise RecipeError(str(e)) from None
    for key in ("site", "version"):
        if not fm.get(key) or not isinstance(fm[key], str):
            raise RecipeError(f"missing {key}")
    for key in fm:
        if key not in FRONT_KEYS:
            raise RecipeError(f"unknown front-matter key {key!r} (allowed: {', '.join(FRONT_KEYS)})")
    words = fm.get("words") or {}
    approvals = fm.get("approvals") or {}
    if not isinstance(words, dict):
        raise RecipeError("words: must be 'core word: site word' lines")
    if not isinstance(approvals, dict):
        raise RecipeError("approvals: must be 'action: level' lines")
    per_day = None
    if "budget" in fm:
        budget = fm["budget"]
        if not isinstance(budget, dict):
            raise RecipeError("budget: must hold 'items_per_day: <number>'")
        for key in budget:
            if key != "items_per_day":
                raise RecipeError(f"budget: unknown setting {key!r} (only items_per_day)")
        n = budget.get("items_per_day", "")
        if not re.fullmatch(r"[0-9]+", n) or int(n) < 1:
            raise RecipeError(f"budget: items_per_day is {n!r}: must be a whole number above 0")
        per_day = int(n)
    keeps = fm.get("keeps_working") or []
    if not isinstance(keeps, list):
        raise RecipeError("keeps_working: must be a list of commands ('- command' lines)")
    settings = fm.get("settings") or {}
    if not isinstance(settings, dict):
        raise RecipeError("settings: must be 'name: value' lines (e.g. '  send_backs: 2', '  models.builder: sonnet')")
    for key, value in settings.items():
        if not SETTING.fullmatch(key):
            raise RecipeError(f"settings: {key!r} is not a setting name (like send_backs or models.builder)")
        if not value:
            raise RecipeError(f"settings: {key} has no value")
    sections, raw_kinds = _sections(_lines(body))
    if not raw_kinds:
        raise RecipeError(
            "the recipe has no kinds of work (add a '## Kinds of work' section with a '### <name>' kind that has a '- Checks:' line)"
        )
    return Recipe(
        text=text,
        site=fm["site"],
        version=fm["version"],
        words=words,
        approvals=approvals,
        items_per_day=per_day,
        keeps_working=keeps,
        kinds={n: _kind(n, ls) for n, ls in raw_kinds.items()},
        extra_rules="\n".join(sections.get("Extra rules", [])).strip(),
        settings=settings,
    )
