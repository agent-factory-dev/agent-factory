"""Make the org project's views match core/ontology-v1/views.yaml, and find what only a person can set.

`build(core, org, title, apply)` returns (changes, steps): one line per view made or updated, and one line per thing the API cannot
do (the sort, group and columns of a view that exists; turning off a built-in workflow). Views it does not know stay.
"""

from lib.v1 import ontology
from lib.v1.boardbuild.fields import BoardError
from lib.v1.gh import projects

FILE = ontology.DIR / "views.yaml"
DIRECTIONS = ("asc", "desc")
BY_HAND = {"sort": "Sort by", "group": "Group by", "columns": "Column by"}


def _sort(name, key):
    field, _, direction = key.rpartition(" ")
    if direction not in DIRECTIONS:
        raise BoardError(f"view {name}: sort {key!r} must end in asc or desc")
    return field, direction


def spec(onto=None):
    """{view name: {layout, filter, fields, sort, group, columns}}, in tab order."""
    onto = onto or ontology.default()
    status = onto.data["states"]["field"].lower()
    out = {}
    for name, v in ontology.parse(FILE.read_text(encoding="utf-8"), str(FILE))["views"].items():
        states = [onto.state(s) for s in v["status"]]
        shown = ",".join(f'"{s}"' if " " in s else s for s in states)
        out[name] = {
            "layout": v["layout"],
            "filter": " ".join(filter(None, [f"{status}:{shown}", v.get("filter")])),
            "fields": v["fields"],
            "sort": [_sort(name, key) for key in v["sort"]],
            "group": v.get("group"),
            "columns": v.get("columns"),
        }
    return out


def _shown(value):
    return ", ".join(f"{field} ({direction})" for field, direction in value) if isinstance(value, list) else value


def build(core, org, title, apply, want=None, say=lambda line: None):
    want = want or spec()
    lines, steps = [], []
    project = next((p for p in projects.list_projects(core, org) if p["title"] == title and not p["closed"]), None)
    have = {v["name"]: v for v in reversed(projects.views(core, project["id"]))} if project else {}  # reversed: the first of a name wins
    ids = projects.field_ids(core, org, project) if project else {}

    def note(line):
        lines.append(line)
        say(line)

    for name, w in want.items():
        unknown = [f for f in [*w["fields"], *(f for f, _ in w["sort"]), w["group"], w["columns"]] if f and project and f not in ids]
        if unknown and apply:
            raise BoardError(f"view {name}: the project has no field {', '.join(dict.fromkeys(unknown))}")
        v = have.get(name)
        if not v:
            if apply:
                projects.create_view(core, org, project, name, w, ids)
            note(f"create view {name}")
            continue
        wrong = [k for k in ("layout", "filter", "fields") if v[k] != w[k]]
        if wrong:
            if apply:
                projects.update_view(core, v["id"], w, ids)
            note(f"update view {name}: {', '.join(wrong)}")
        for key, label in BY_HAND.items():
            if v[key] != w[key]:
                steps.append(
                    f"In {project['url']}/views/{v['number']} (view {name}), set {label} to {_shown(w[key]) or 'none'}, then save the view."
                )

    for w in projects.workflows(core, project["id"]) if project else []:
        if w["enabled"]:
            steps.append(f'In {project["url"]}/workflows, open "{w["name"]}" and turn it off (only the factory\'s loop moves items).')
    return lines, steps
