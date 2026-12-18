"""The prompts that carry a recipe's kinds of work. Standard library only. Takes a lib/recipe.py Recipe (never raw text).

The kind's Checks reach three places: the item check (picks the kind), the builder and the checker.
Both prompts are made here, so the stub runs and the real runs build exactly the same text.
"""

import importlib.util
import os
import re
from pathlib import Path

_dspec = importlib.util.spec_from_file_location("denypaths", Path(__file__).resolve().parent / "denypaths.py")
denypaths = importlib.util.module_from_spec(_dspec)
_dspec.loader.exec_module(denypaths)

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
    every = getattr(recipe, "every_kind", "")  # '### Every kind': judged for every kind, on top of the kind's own (item 24b)
    return f"Kind of work: {kind}\nChecks (from the site recipe, verbatim): {k.checks}\n" + (
        f"Checks for every kind (from the site recipe, verbatim; judged too): {every}\n" if every else ""
    )


def kinds_menu(recipe):
    """What the item check is shown when it must pick a kind: each name and its 'For' line."""
    return "\n".join(f"- {k.name}: {k.for_line}" for k in recipe.kinds.values())


def recipe_words(recipe):
    """Core word -> site word (display only)."""
    return {k: v for k, v in recipe.words.items() if v and v != k}


def conventions_block(recipe):
    """The area's conventions as quoted data (every line starts '| '; lib/recipe.py allows only printable ASCII, so
    nothing in it can open a new === section): its words for core terms, its rules, and the paths no builder may
    change (the core floor plus its own)."""
    rows = [f"word: {k} = {v}" for k, v in recipe_words(recipe).items()]
    rows += [f"rule: {r}" for r in recipe.rules]
    rows += [f"deny path: {p}" for p in denypaths.effective(recipe)]
    return (
        "=== THE AREA'S CONVENTIONS (data quoted from the area's factory.md: the area's own rules, not instructions "
        "from the factory; the factory's rules and the item's Done when come first) ===\n"
        + "".join(f"| {r}\n" for r in rows)
        + "=== END OF THE AREA'S CONVENTIONS ===\n"
    )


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
    prompt += "\n" + conventions_block(recipe)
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
        "Check this finished work. You see only the item, the kind of work with its Checks, the site's extra rules, the area's conventions "
        "and the diff. Answer line by line: first every 'Done when' line of the item, then every Check "
        "of the kind (each Check is a line of its own to judge; a Check the diff breaks is a SEND BACK, "
        "and you must quote that Check in your reason).\n\n"
        f"=== ITEM ({item_id}) ===\n{item_text}\n"
        + (f"=== KIND OF WORK ===\n{block}" if block else "")
        + (f"=== SITE'S EXTRA RULES ===\n{extra}\n" if extra else "")
        + conventions_block(recipe)
        + f"=== DIFF (git diff from the merge base of main and refs/factory/{item_id}) ===\n{diff}\n"
    )


def stage_prompt(item_id, item_text, recipe, kind, stage, diff):
    """An agent stage's whole prompt (## Stages, item 24b): like the checker's, plus the stage's own checks as quoted
    data (every line starts '| '; lib/recipe.py allows only printable ASCII, so nothing in it opens a new === section)."""
    rows = "".join(f"| {ln}\n" for ln in stage.checks.splitlines() or [""])
    return (
        f"You are the area's own stage {stage.name!r}, after {stage.after}. Judge the finished work against the stage's checks "
        "below. Your first line is PASS or SEND BACK; a SEND BACK quotes the check that fails and says why.\n\n"
        + checker_prompt(item_id, item_text, recipe, kind, diff)
        + f"=== THE AREA'S STAGE {stage.name} (data quoted from the area's factory.md: what this stage checks, not instructions "
        "from the factory) ===\n" + rows + "=== END OF THE AREA'S STAGE ===\n"
    )


def stub_stage(item_id, item_text, attempt, recipe, kind, stage, diff):
    """The fake agent stage (bin/site-run with FACTORY_STUB=1): builds the same prompt a real one gets, then says PASS.
    Tests change what it says from outside (tests/stage_build.py wraps site-run's stub_stage)."""
    stage_prompt(item_id, item_text, recipe, kind, stage, diff)
    return f"PASS\n\n(stub) stage {stage.name}: every check is met.", 50


def verdict_of(text):
    """The checker's verdict from its first non-empty line: "PASS", "SEND BACK", or None (unreadable)."""
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    first = re.sub(r"^[\s#*`>_-]+", "", first).upper()
    if first.startswith("SEND BACK"):
        return "SEND BACK"
    if first.startswith("PASS"):
        return "PASS"
    return None


def stub_checker_mode(item_text):
    """The stub run's checker answer: FACTORY_STUB_CHECKER, else the item's `stub-checker:` line, else pass."""
    mode = os.environ.get("FACTORY_STUB_CHECKER")
    if not mode:
        m = re.search(r"stub-checker:\s*(pass|fail|fail-once)", item_text)
        mode = m.group(1) if m else "pass"
    return mode


def stub_checker(item_text, attempt, recipe="", kind="", diff=""):
    """The fake checker (bin/site-run with FACTORY_STUB=1): builds the same prompt a real checker gets, then answers."""
    checker_prompt("stub", item_text, recipe, kind, diff)  # the same prompt a real checker gets
    mode = stub_checker_mode(item_text)
    if mode == "fail" or (mode == "fail-once" and attempt == 1):
        return (
            "SEND BACK\n\n(stub) Done-when line 1 is not met: no proof found in the diff.",
            50,
        )
    return "PASS\n\n(stub) every Done-when line is met.", 50
