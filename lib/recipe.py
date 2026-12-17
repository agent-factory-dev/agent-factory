"""The one parser for a site's recipe.md. Standard library only; load by path.

Every script that reads a recipe for a decision (recipe-check, item-check, site-run, lib/kinds.py)
calls load() and nothing else reads the raw text. Strict: anything odd raises RecipeError.
"""

import importlib.util
import re
from dataclasses import dataclass, field
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "ontology", Path(__file__).resolve().parent.parent / "core" / "ontology.py"
)
ontology = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ontology)

FRONT_KEYS = ("site", "version", "words", "approvals", "budget", "keeps_working")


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
    words: dict = field(
        default_factory=dict
    )  # core word -> site word (may be '' if the recipe left it empty)
    approvals: dict = field(default_factory=dict)  # action -> level, as written
    items_per_day: int | None = None
    keeps_working: list = field(default_factory=list)
    kinds: dict = field(default_factory=dict)  # name -> Kind
    extra_rules: str = ""


def _strip(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def _checks(text):
    m = re.search(
        r"^[-*]\s*Checks:[ \t]*(.*?)(?=^[-*]\s*[A-Za-z ]+:|\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    return m.group(1).strip() if m else ""


def _section(body, title):
    found = re.findall(
        rf"^##[ \t]*{title}[ \t]*$(.*?)(?=^##\s|\Z)", body, re.MULTILINE | re.DOTALL
    )
    if len(found) > 1:
        raise RecipeError(f"the recipe has more than one '## {title}' section")
    return found[0] if found else None


def _front(lines):
    """(front matter lines, body text). The first line must be '---'; the next '---' line closes it."""
    if not lines or lines[0].rstrip() != "---":
        raise RecipeError(
            "recipe.md has no front matter (a --- block with site: and version:)"
        )
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            return lines[1:i], "\n".join(lines[i + 1 :])
    raise RecipeError("the front matter is not closed (no second --- line)")


def _kinds(body):
    section = _section(body, "Kinds of work")
    out = {}
    parts = re.split(r"^###(?!#)[ \t]*", section or "", flags=re.MULTILINE)[1:]
    for part in parts:
        name, _, rest = part.partition("\n")
        name = name.strip()
        if not name:
            raise RecipeError("a '###' kind heading has no name")
        if name in out:
            raise RecipeError(f"kind {name!r} appears twice")
        checks = _checks(rest)
        if not checks:
            raise RecipeError(
                f"kind {name!r}: no Checks (add a '- Checks:' line saying what the checker looks at)"
            )
        m = re.search(r"^[-*]\s*For:[ \t]*(.*)$", rest, re.MULTILINE)
        out[name] = Kind(name, checks, m.group(1).strip() if m else "", rest)
    if not out:
        raise RecipeError(
            "the recipe has no kinds of work (add a '## Kinds of work' section with a '### <name>' kind that has a '- Checks:' line)"
        )
    return out


def load(text):
    """Parse a recipe once. Returns a Recipe or raises RecipeError."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    front, body = _front(lines)
    for ln in front:
        if ln.lstrip().startswith("##"):
            raise RecipeError(
                f"a heading inside the front matter: {ln.strip()!r} (kinds go below the closing ---)"
            )
    try:
        fm = ontology.parse("\n".join(front), "recipe front matter")
    except ValueError as e:
        raise RecipeError(str(e)) from None
    for key in ("site", "version"):
        if not fm.get(key) or not isinstance(fm[key], str):
            raise RecipeError(f"missing {key}")
    for key in fm:
        if key not in FRONT_KEYS:
            raise RecipeError(
                f"unknown front-matter key {key!r} (allowed: {', '.join(FRONT_KEYS)}; settings belong in site.yaml)"
            )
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
                raise RecipeError(
                    f"budget: unknown setting {key!r} (only items_per_day)"
                )
        n = budget.get("items_per_day", "")
        if not re.fullmatch(r"[0-9]+", n) or int(n) < 1:
            raise RecipeError(
                f"budget: items_per_day is {n!r}: must be a whole number above 0"
            )
        per_day = int(n)
    keeps = fm.get("keeps_working") or []
    if not isinstance(keeps, list):
        raise RecipeError(
            "keeps_working: must be a list of commands ('- command' lines)"
        )
    body = _strip(body)
    extra = _section(body, "Extra rules")
    return Recipe(
        text=text,
        site=fm["site"],
        version=fm["version"],
        words=words,
        approvals=approvals,
        items_per_day=per_day,
        keeps_working=keeps,
        kinds=_kinds(body),
        extra_rules=(extra or "").strip(),
    )
