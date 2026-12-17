"""A recipe's kinds of work, and the prompts that carry them. Standard library only; load by path.

The kind's Checks reach three places: the item check (picks the kind), the builder and the checker.
Both prompts are made here, so the stub runs and the real runs build exactly the same text.
"""

import importlib.util
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "ontology", Path(__file__).resolve().parent.parent / "core" / "ontology.py"
)
ontology = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ontology)

UNCLEAR = "Which kind of work is this? Name one of the recipe's kinds in a 'Kind: <name>' line."


def _strip(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def kinds(recipe):
    """{kind name: its text} for each ### heading under '## Kinds of work' (comments removed)."""
    m = re.search(
        r"^##\s*Kinds of work\s*$(.*?)(?=^##\s|\Z)",
        _strip(recipe),
        re.MULTILINE | re.DOTALL,
    )
    out = {}
    for part in re.split(r"^###\s*", m.group(1) if m else "", flags=re.MULTILINE)[1:]:
        name, _, rest = part.partition("\n")
        out[name.strip()] = rest
    return out


def checks_of(text):
    m = re.search(
        r"^[-*]\s*Checks:[ \t]*(.*?)(?=^[-*]\s*[A-Za-z ]+:|\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    return m.group(1).strip() if m else ""


def extra_rules(recipe):
    m = re.search(
        r"^##\s*Extra rules\s*$(.*?)(?=^##\s|\Z)",
        _strip(recipe),
        re.MULTILINE | re.DOTALL,
    )
    return m.group(1).strip() if m else ""


def item_kind(item_text):
    """The name on the item's own `Kind: <name>` line, or ''."""
    m = re.search(r"^[ \t]*Kind:[ \t]*(.+?)[ \t]*$", item_text, re.MULTILINE)
    return m.group(1).strip("`*_ ") if m else ""


def resolve(recipe, named, picked=""):
    """(kind, question): the item's named kind, else the one the item check picked. Strict: the name must be
    exactly one of the recipe's kinds, else a question (unclear). A recipe with no kinds is unclear too."""
    known = kinds(recipe)
    if not known:
        return (
            "",
            "This recipe has no kinds of work, so no Checks can be applied. Add a '## Kinds of work' section with at least one kind.",
        )
    if named:
        return (
            (named, "")
            if named in known
            else (
                "",
                f"The item names the kind {named!r}, which this recipe does not have (kinds: {', '.join(known)}). {UNCLEAR}",
            )
        )
    return (picked, "") if picked in known else ("", UNCLEAR)


def kind_block(recipe, kind):
    known = kinds(recipe)
    if kind not in known:
        return ""
    return f"Kind of work: {kind}\nChecks (from the site recipe, verbatim): {checks_of(known[kind])}\n"


def kinds_menu(recipe):
    """What the item check is shown when it must pick a kind: each name and its 'For' line."""
    out = []
    for name, text in kinds(recipe).items():
        m = re.search(r"^[-*]\s*For:[ \t]*(.*)$", text, re.MULTILINE)
        out.append(f"- {name}: {m.group(1).strip() if m else ''}")
    return "\n".join(out)


def recipe_words(recipe):
    """Core word -> site word from the recipe's front matter (display only)."""
    m = re.match(r"---\n(.*?)\n---", recipe, re.DOTALL)
    try:
        fm = ontology.parse(m.group(1)) if m else {}
    except ValueError:
        return {}
    w = fm.get("words")
    return {k: v for k, v in w.items() if v and v != k} if isinstance(w, dict) else {}


def build_prompt(item_id, item_text, recipe, repo, branch, reasons, kind=""):
    """The builder's whole prompt: built only from this site's recipe, item, kind and work clone."""
    words = recipe_words(recipe)
    names = ("\nThis site's own words (use them when you write to people; they are display only): "
             + ", ".join(f"{k} = {v}" for k, v in words.items()) + "\n") if words else ""  # fmt: skip
    prompt = (
        f"Use the work-item skill. Build this item.\n{names}\nRepo folder (work only here): {repo}\n"
        f"Branch (already checked out; commit on it, never push): {branch}\n\n"
        f"=== SITE RECIPE ===\n{recipe}\n=== ITEM ({item_id}) ===\n{item_text}\n"
    )
    block = kind_block(recipe, kind)
    if block:
        prompt += f"\n=== KIND OF WORK (the checker judges your work against these Checks too) ===\n{block}"
    if reasons:
        prompt += (
            "\n=== SENT BACK BY THE CHECKER: fix exactly these reasons, commit, report ===\n"
            + reasons + "\n"
        )  # fmt: skip
    return prompt


def checker_prompt(item_id, item_text, recipe, kind, diff):
    """The checker's whole prompt: the item, the kind and its Checks, the site's Extra rules, then the diff."""
    block = kind_block(recipe, kind)
    extra = extra_rules(recipe)
    return (
        "Check this finished work. You see only the item, the kind of work with its Checks, the site's extra "
        "rules and the diff. Answer line by line: first every 'Done when' line of the item, then every Check "
        "of the kind (each Check is a line of its own to judge; a Check the diff breaks is a SEND BACK, "
        "and you must quote that Check in your reason).\n\n"
        f"=== ITEM ({item_id}) ===\n{item_text}\n"
        + (f"=== KIND OF WORK ===\n{block}" if block else "")
        + (f"=== SITE'S EXTRA RULES ===\n{extra}\n" if extra else "")
        + f"=== DIFF (git diff from the merge base of main and refs/factory/{item_id}) ===\n{diff}\n"
    )
