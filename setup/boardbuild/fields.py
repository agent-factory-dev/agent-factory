"""Make an org's project, Status options, project fields, issue fields and issue types match the ontology.

`build(core, org, apply)` returns one line per change (and gives each to `say` once made); with apply=False it only reads. It never deletes: fields, issue types and
issue-field options it does not know stay. Status options must match exactly, so an unknown one goes, but only while no item holds it.
"""

from control import board_fields
from control.status import CODE_STATUS
from github import fields, hierarchy, projects

SELECT = "single_select"


class BoardError(ValueError):
    pass


class Unsettled(BoardError):
    """GitHub does not show yet what was just written, or may not: look again later."""


class Creates:
    """Keeps a setup that starts over from creating a thing twice. GitHub's lists can lag behind, and a create that it answers
    with an error may have been done. So a thing of `done` (the lines of the changes made) is never created again, and one whose
    create failed is looked for LOOKS more times, with a wait before each, before the next try."""

    LOOKS = 2

    def __init__(self, done):
        self.done, self.looks = done, {}  # looks: {line: how often it is still to be looked for}

    def before(self, line):
        if line in self.done:
            raise Unsettled(f"GitHub does not show it yet: {line}")
        if self.looks.get(line):
            self.looks[line] -= 1
            raise Unsettled(f"it may have been done although GitHub answered with an error: {line}")
        self.looks[line] = self.LOOKS  # counts only if the create fails: else the line is in `done`


def _same_type(name, have, want):
    if have.lower() != want.lower():
        raise BoardError(f"field {name!r} is {have.lower()} on GitHub but {want} in the ontology; GitHub cannot change a field's type")


def build(core, org, apply, want=None, say=lambda line: None, creates=None):
    want = want or board_fields.spec()
    lines = []

    def do(line, fn, *args):
        """Note one change; make it only when applying. Returns what the call returned, else None."""
        if apply and creates and line.startswith(("create", "show")):
            creates.before(line)
        made = fn(core, *args) if apply else None
        lines.append(line)
        say(line)
        return made

    _refuse_foreign(core, org, want["title"])  # first: nothing is changed for a board that is not the factory's
    _types(core, org, want, do)
    ids = _issue_fields(core, org, want, do)
    _project(core, org, want, do, ids)
    return lines


def _refuse_foreign(core, org, title):
    """Stop at a project of this title that somebody else uses: it holds items and has no `Code status` field, which every board of the
    factory has before its first item. The loop would clear the Status of cards it did not file. An empty one is used: a build that
    was cut short leaves one too."""
    project = next((p for p in projects.list_projects(core, org) if p["title"] == title and not p["closed"]), None)
    if not project or any(f["name"] == CODE_STATUS for f in fields.list_project_fields(core, project["id"])):
        return
    if projects.items(core, project["id"]):
        raise BoardError(
            f"the project {title!r} ({project['url']}) holds items and was not made by the factory, which would change their Status; "
            "rename that project on GitHub, then run this again"
        )


def _types(core, org, want, do):
    have = {t["name"]: t for t in hierarchy.list_types(core, org)}
    for name, meaning in want["types"].items():
        t = have.get(name)
        if not t:
            do(f"create issue type {name}", hierarchy.ensure_type, org, name, meaning)
        elif not t["is_enabled"] or t["description"] != meaning:
            do(f"update issue type {name}", hierarchy.update_type, org, t, meaning)


def _issue_fields(core, org, want, do):
    """Returns {field name: node id}; a field that does not exist yet (dry run) maps to None."""
    have = {f["name"]: f for f in fields.list_issue_fields(core, org)}
    ids = {}
    for name, w in want["issue-fields"].items():
        f, options = have.get(name), w["options"]
        if not f:
            shown = f" ({', '.join(options)})" if options else ""
            f = do(f"create issue field {name}: {w['type']}{shown}", fields.create_issue_field, org, name, w["type"], options, w["meaning"])
            ids[name] = f["node_id"] if f else None
            continue
        ids[name] = f["node_id"]
        _same_type(name, f["data_type"], w["type"])
        if w["type"] == SELECT:
            now = [o["name"] for o in fields.ordered(f["options"])]
            renames = {old: new for new, old in w["was"].items() if old in now and new not in now}
            kept = [renames.get(o, o) for o in now]
            target = options + [o for o in kept if o not in options]  # an option someone else added stays, after ours
            if now != target:
                do(
                    f"update issue field {name} options: {', '.join(now)} -> {', '.join(target)}",
                    fields.set_issue_field_options, org, f, target, renames,
                )  # fmt: skip
        if f["description"] != w["meaning"]:
            do(f"update issue field {name} description", fields.describe_issue_field, org, f, w["meaning"])
    return ids


def _project(core, org, want, do, issue_field_ids):
    title = want["title"]
    named = [p for p in projects.list_projects(core, org) if p["title"] == title]
    project = next((p for p in named if not p["closed"]), None)
    if named and not project:
        raise BoardError(f"the project {title!r} is closed; reopen it on GitHub first")
    fresh = not project
    if fresh:
        project = do(f"create project {title}", projects.create, org, title)
    pid = project["id"] if project else None
    have = {f["name"]: f for f in fields.list_project_fields(core, pid)} if pid else {}

    status, options = want["status"]
    now = [o["name"] for o in have[status]["options"]] if status in have else []
    if now != options:
        gone = set(now) - set(options)
        held = {} if fresh or not gone else {i["values"].get(status): i["issue"] for i in projects.items(core, pid)}
        used = sorted(gone & set(held))
        if used:
            raise BoardError(f"{status} options not in the ontology still hold items: {', '.join(used)}; move those items first")
        do(f"set {status} options: {', '.join(options)}", fields.set_options, pid, have.get(status, {}).get("id"), options)

    for name, w in want["project-fields"].items():
        if name in have:
            _same_type(name, have[name]["dataType"], w["type"])
        else:
            do(f"create project field {name}: {w['type']}", fields.create_project_field, pid, name, w["type"].upper())
    for name, node_id in issue_field_ids.items():
        if name not in have:
            do(f"show issue field {name} on the project", fields.show_issue_field, pid, node_id)
        elif not have[name]["isIssueField"]:
            raise BoardError(f"the project has its own field {name!r}, which hides the issue field; rename or remove it on GitHub first")
