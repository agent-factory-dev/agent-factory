"""The prompts that carry a recipe's kinds of work. Standard library only. Takes a lib/recipe.py Recipe (never raw text).

The kind's Checks reach three places: the item check (picks the kind), the builder and the checker.
Both prompts are made here, so the stub runs and the real runs build exactly the same text.
"""

import re

UNCLEAR = "Which kind of work is this? Name one of the recipe's kinds in a 'Kind: <name>' line."


def item_kind(item_text):
    """The name on the item's own `Kind: <name>` line, or ''."""
    m = re.search(r"^[ \t]*Kind:[ \t]*(.+?)[ \t]*$", item_text, re.MULTILINE)
    return m.group(1).strip("`*_ ") if m else ""


def resolve(recipe, named, picked=""):
    """(kind, question): the item's named kind, else the one the item check picked. Strict: the name must be
    exactly one of the recipe's kinds, with Checks, else a question (unclear)."""
    known = {n: k for n, k in recipe.kinds.items() if k.checks}
    if not known:
        return (
            "",
            "This recipe has no kinds of work with Checks, so none can be applied. Add a '## Kinds of work' section with at least one kind.",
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
    k = recipe.kinds.get(kind)
    if k is None or not k.checks:  # an empty Checks is unclear, never a block
        return ""
    return f"Kind of work: {kind}\nChecks (from the site recipe, verbatim): {k.checks}\n"


def kinds_menu(recipe):
    """What the item check is shown when it must pick a kind: each name and its 'For' line."""
    return "\n".join(f"- {k.name}: {k.for_line}" for k in recipe.kinds.values())


def recipe_words(recipe):
    """Core word -> site word (display only)."""
    return {k: v for k, v in recipe.words.items() if v and v != k}


def build_prompt(item_id, item_text, recipe, repo, branch, reasons, kind=""):
    """The builder's whole prompt: built only from this site's recipe, item, kind and work clone."""
    words = recipe_words(recipe)
    names = ("\nThis site's own words (use them when you write to people; they are display only): "
             + ", ".join(f"{k} = {v}" for k, v in words.items()) + "\n") if words else ""  # fmt: skip
    prompt = (
        f"Use the work-item skill. Build this item.\n{names}\nRepo folder (work only here): {repo}\n"
        f"Branch (already checked out; commit on it, never push): {branch}\n\n"
        f"=== SITE RECIPE ===\n{recipe.text}\n=== ITEM ({item_id}) ===\n{item_text}\n"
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
    extra = recipe.extra_rules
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


def verdict_of(text):
    """The checker's verdict from its first non-empty line: "PASS", "SEND BACK", or None (unreadable)."""
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    first = re.sub(r"^[\s#*`>_-]+", "", first).upper()
    if first.startswith("SEND BACK"):
        return "SEND BACK"
    if first.startswith("PASS"):
        return "PASS"
    return None
