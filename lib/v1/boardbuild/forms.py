"""The work repo's issue forms, one per job type, and the Actions workflow that checks an issue against its form.

Both are made from the ontology's job types and the templates in templates/v1/, and written to the work repo in one commit.
A form whose job type is gone stays; remove it by hand.
"""

import json
from pathlib import Path

from lib.v1 import ontology
from lib.v1.gh import files

TEMPLATES = Path(__file__).resolve().parent.parent.parent.parent / "templates" / "v1"
WORK_REPO = "work"  # SPEC: one central repo per org


def _fill(template, **values):
    text = (TEMPLATES / template).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace(f"@{key}@", json.dumps(value))  # a JSON string is a quoted YAML string
    return text


def render(onto=None):
    """{path in the work repo: text}."""
    jobtypes = (onto or ontology.default()).jobtypes
    out = {}
    for name, jt in jobtypes.items():
        head = _fill("issue-forms/form.yml", NAME=name, MEANING=jt["meaning"], TYPE=jt["github-type"])
        sections = [_fill("issue-forms/section.yml", ID=s.lower().replace(" ", "-"), SECTION=s) for s in jt["required-sections"]]
        out[f".github/ISSUE_TEMPLATE/{name.lower()}.yml"] = head + "".join(sections)
    by_type = {jt["github-type"]: {"name": name, "sections": jt["required-sections"]} for name, jt in jobtypes.items()}
    out[".github/workflows/issue-form-check.yml"] = _fill("workflows/issue-form-check.yml", FORMS=json.dumps(by_type))
    return out


def build(core, org, apply, say=lambda line: None):
    """One line per file that is missing or different; with apply=True they are written first, in one commit."""
    repo, want = f"{org}/{WORK_REPO}", render()
    branch, head, have = files.read(core, repo, list(want))
    changed = {path: text for path, text in want.items() if have[path] != text}
    if changed and apply:
        files.commit(core, repo, branch, head, changed, "Issue forms and their check, from the factory's job types")
    lines = [f"{'write' if have[path] is None else 'update'} {path} in {repo}" for path in changed]
    for line in lines:
        say(line)
    return lines
