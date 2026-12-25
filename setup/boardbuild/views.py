"""Make the org project's views match core/ontology-v1/views.yaml, and find what only a person can set.

`build(core, org, title, apply)` returns (changes, steps): one line per view made or updated, and one line per thing the API cannot
do (the sort, group and columns of a view that exists, or its fields when one is Type; turning off a built-in workflow). Views it
does not know stay. GitHub never reports the field Type in a view, so its presence is not compared, and a view that should be grouped by Type matches one with no group.
"""

from control import board_fields, ontology
from github import projects
from setup.boardbuild.fields import BoardError, Unsettled

FILE = ontology.DIR / "views.yaml"
DIRECTIONS = ("asc", "desc")
TOP = {"built-in-fields", "workflows-allowed", "views"}
REQUIRED, OPTIONAL = {"meaning", "layout", "status", "sort", "fields"}, {"filter", "group", "columns"}
BY_HAND = {"fields": "the fields shown", "sort": "Sort by", "group": "Group by", "columns": "Column by"}


def _sort(name, key):
    field, _, direction = key.rpartition(" ")
    if direction not in DIRECTIONS:
        raise BoardError(f"view {name}: sort {key!r} must end in asc or desc")
    return field, direction


def spec(onto=None):
    """{view name: {layout, filter, fields, sort, group, columns}}, in the order they are made."""
    onto = onto or ontology.default()
    data, board = ontology.parse(FILE.read_text(encoding="utf-8"), str(FILE)), board_fields.spec(onto)
    if wrong := TOP ^ set(data):
        raise BoardError(f"{FILE.name}: missing or unknown keys: {', '.join(sorted(wrong))}")
    for key in ("built-in-fields", "workflows-allowed"):
        if not isinstance(data[key], list):
            raise BoardError(f"{FILE.name}: {key} must be a list")
    status = board["status"][0]
    known = {status, *data["built-in-fields"], *board["project-fields"], *board["issue-fields"]}
    out = {}
    for name, v in data["views"].items():
        if wrong := (REQUIRED - set(v)) | (set(v) - REQUIRED - OPTIONAL):
            raise BoardError(f"view {name}: missing or unknown keys: {', '.join(sorted(wrong))}")
        states = [onto.state(s) for s in v["status"]]
        shown = ",".join(f'"{s}"' if " " in s else s for s in states)
        out[name] = {
            "layout": v["layout"],
            "filter": " ".join(filter(None, [f"{status.lower()}:{shown}", v.get("filter")])),
            "fields": v["fields"],
            "sort": [_sort(name, key) for key in v["sort"]],
            "group": v.get("group"),
            "columns": v.get("columns"),
        }
        onto._check(f"layout of view {name}", v["layout"], projects.LAYOUTS)
        for f in (*v["fields"], *(f for f, _ in out[name]["sort"]), v.get("group"), v.get("columns")):
            if f is not None:
                onto._check(f"field of view {name}", f, known)
    return out


def _shown(value):
    if isinstance(value, list):
        return ", ".join(v if isinstance(v, str) else f"{v[0]} ({v[1]})" for v in value)
    return value or "none"


def _differs(live, want, readable):
    """The keys in which a live view is not as written, judged on what GitHub reports: field order and unreadable fields do not count."""
    out = [k for k in ("layout", "filter", "sort", "columns") if live[k] != want[k]]
    if set(live["fields"]) != {f for f in want["fields"] if f in readable}:
        out.append("fields")
    if live["group"] != (want["group"] if want["group"] in readable else None):  # a group GitHub cannot report reads as none
        out.append("group")
    return out


def build(core, org, title, apply, want=None, say=lambda line: None, creates=None):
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
            raise Unsettled(f"view {name}: the project has no field {', '.join(dict.fromkeys(unknown))}")
        v = have.get(name)
        if not v:
            if apply:
                if creates:
                    creates.before(f"create view {name}")
                projects.create_view(core, org, project, name, w, ids)
            note(f"create view {name}")
            continue
        nodes = {f: node for f, (_, node) in ids.items() if node}
        wrong = _differs(v, w, nodes)
        whole = all(f in nodes for f in w["fields"])  # else sending the list would drop the field GitHub does not take
        by_api = [k for k in wrong if k in ("layout", "filter") or (k == "fields" and whole)]
        if by_api:
            if apply:
                projects.update_view(
                    core, v["id"], w["layout"], w["filter"], [nodes[f] for f in w["fields"]] if "fields" in by_api else None
                )
            note(f"update view {name}: {', '.join(by_api)}")
        for key in wrong:
            if key not in by_api:
                where = f"{project['url']}/views/{v['number']}"
                steps.append(f"In {where} (view {name}), set {BY_HAND[key]} to {_shown(w[key])}, then save the view.")

    allowed = ontology.parse(FILE.read_text(encoding="utf-8"), str(FILE))["workflows-allowed"]
    for w in projects.workflows(core, project["id"]) if project else []:
        if w["enabled"] and w["name"] not in allowed:
            steps.append(
                f'In {project["url"]}/workflows, open "{w["name"]}" and turn it off (only the factory\'s loop moves and closes items).'
            )
    return lines, steps
