"""The one parser for an area's site file, factory.md (the recipe and its `settings:`). Standard library only; load by path.

Every script that reads the site file for a decision (recipe-check, item-check, site-run, factory-config,
lib/kinds.py) calls load() and nothing else reads the raw text. The text always comes from the trusted repo's
main (lib/sitefile.py), never from a working tree. Strict: anything odd raises RecipeError.
"""

import importlib.util
import re
from dataclasses import dataclass, field
from pathlib import Path

_spec = importlib.util.spec_from_file_location("ontology", Path(__file__).resolve().parent.parent / "core" / "ontology.py")
ontology = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ontology)

FRONT_KEYS = ("site", "version", "words", "approvals", "budget", "keeps_working", "settings")
SETTING = re.compile(r"[a-z_]+(\.[a-z_-]+)?")  # send_backs, models.builder, stage_minutes.checking-item


# Item 27d: keys the site file may never hold, whatever their value. Checked before "unknown key", so the refusal says
# why. The wall is built by code only; the plugin is pinned per area (factory-install --area); floors live in the plugin.
CODE_ONLY = {
    "wall": "the wall is built by code only (lib/wall.py)",
    "sandbox": "the wall is built by code only (lib/wall.py)",
    "permissions": "the wall is built by code only (lib/wall.py)",
    "deny": "the wall is built by code only (lib/wall.py)",
    "allow": "the wall is built by code only (lib/wall.py)",
    "plugin": "the plugin version is pinned per area by its owner (factory-install --area), never by the site file",
    "floor": "the floors live in the plugin (core/ontology.yaml); the site file cannot set or lower one",
    "floors": "the floors live in the plugin (core/ontology.yaml); the site file cannot set or lower one",
}


def code_only(key):
    """Why `key` (a front-matter key or a setting name) may never be in the site file, or ''. Its first part (before
    any '.', '_' or '-', any case) decides: wall, sandbox.enabled, plugin_version, Floors.send_backs_max ..."""
    head = re.split(r"[._\- ]", str(key).strip().lower(), maxsplit=1)[0]
    why = CODE_ONLY.get(head, "")
    return f"{key!r} may not be in factory.md: {why}" if why else ""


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
    """One rule: every character is printable ASCII (0x20-0x7E) or a tab. Anything else is refused, naming the line and
    the character (U+XXXX): controls, DEL, lookalikes, invisible or "printable" fillers (U+034F, U+3164), every
    non-ASCII letter. What a person sees of the file is then all there is. Only \\n ends a line; a \\r just before it
    is dropped (CRLF files)."""
    lines = text.split("\n")
    for n, ln in enumerate(lines, 1):
        if n < len(lines):  # only a \r followed by \n is a line end; a last-line \r is refused below
            ln = ln.removesuffix("\r")
        if m := next((c for c in ln if c != "\t" and not " " <= c <= "~"), None):
            raise RecipeError(f"line {n}: a character that is not printable ASCII or a tab (U+{ord(m):04X}) is not allowed in factory.md")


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
        if code_only(key):
            raise RecipeError(code_only(key))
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
        if code_only(key):
            raise RecipeError(f"settings: {code_only(key)}")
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
