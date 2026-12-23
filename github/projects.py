"""Org projects (Projects v2, GraphQL): create, find, items, views. Fields and their values are in fields.py."""

PROJECT = "id number title url closed"


def owner_id(core, org):
    """The org's node id, which createProjectV2 needs as ownerId."""
    q = "query OrgId($login: String!) { organization(login: $login) { id } }"
    return core.graphql(q, {"login": org})["organization"]["id"]


def create(core, org, title):
    q = "mutation CreateProject($input: CreateProjectV2Input!) { createProjectV2(input: $input) { projectV2 { @@ } } }".replace(
        "@@", PROJECT
    )
    return core.graphql(q, {"input": {"ownerId": owner_id(core, org), "title": title}})["createProjectV2"]["projectV2"]


def list_projects(core, org):
    q = (
        "query OrgProjects($login: String!, $after: String) { organization(login: $login) { projectsV2(first: 100, after: $after) { "
        "nodes { @@ } pageInfo { hasNextPage endCursor } } } }"
    ).replace("@@", PROJECT)
    out, after = [], None
    while True:
        page = core.graphql(q, {"login": org, "after": after})["organization"]["projectsV2"]
        out += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


def find(core, org, title):
    """The org's project with this title, or None (lets the board build be idempotent)."""
    return next((p for p in list_projects(core, org) if p["title"] == title), None)


def add_item(core, project_id, content_node_id):
    """Put an issue (its `node_id`) on the project. Returns the project item id; adding twice returns the same item."""
    q = "mutation AddItem($input: AddProjectV2ItemByIdInput!) { addProjectV2ItemById(input: $input) { item { id } } }"
    return core.graphql(q, {"input": {"projectId": project_id, "contentId": content_node_id}})["addProjectV2ItemById"]["item"]["id"]


_VALUES = (
    "fieldValues(first: 50) { nodes { "
    "... on ProjectV2ItemFieldSingleSelectValue { name field { ... on ProjectV2FieldCommon { name } } } "
    "... on ProjectV2ItemFieldTextValue { text field { ... on ProjectV2FieldCommon { name } } } "
    "... on ProjectV2ItemFieldNumberValue { number field { ... on ProjectV2FieldCommon { name } } } "
    "... on ProjectV2ItemFieldDateValue { date field { ... on ProjectV2FieldCommon { name } } } } } "
)


def _values(nodes):
    """{field name: value}; a single-select value is the option's name."""
    out = {}
    for v in nodes:
        key = next((k for k in ("name", "text", "number", "date") if v.get(k) is not None), None)
        if key:
            out[v["field"]["name"]] = v[key]
    return out


def items(core, project_id):
    """Every item: {id, issue: {id, number, repo, type}, values: {field name: value}}. Single-select values are the option's name."""
    q = (
        "query ProjectItems($id: ID!, $after: String) { node(id: $id) { ... on ProjectV2 { items(first: 100, after: $after) { "
        "nodes { id content { ... on Issue { id number issueType { name } repository { nameWithOwner } } } "
        "@@ } "
        "pageInfo { hasNextPage endCursor } } } } }"
    ).replace("@@", _VALUES)
    out, after = [], None
    while True:
        page = core.graphql(q, {"id": project_id, "after": after})["node"]["items"]
        for n in page["nodes"]:
            c = n.get("content") or {}
            issue = {"id": c.get("id"), "number": c.get("number"), "repo": (c.get("repository") or {}).get("nameWithOwner")}
            issue["type"] = (c.get("issueType") or {}).get("name")
            out.append({"id": n["id"], "issue": issue, "values": _values(n["fieldValues"]["nodes"])})
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


def item_of_issue(core, project_id, repo, number):
    """One issue's place on the project: {node_id, id, values}. `id` is None and `values` empty when it is not on it."""
    q = (
        "query IssueItem($owner: String!, $name: String!, $number: Int!, $after: String) { repository(owner: $owner, name: $name) { "
        "issue(number: $number) { id projectItems(first: 100, after: $after, includeArchived: true) { nodes { id project { id } @@ } "
        "pageInfo { hasNextPage endCursor } } } } }"
    ).replace("@@", _VALUES)
    owner, name = repo.split("/")
    after = None
    while True:
        issue = core.graphql(q, {"owner": owner, "name": name, "number": number, "after": after})["repository"]["issue"]
        page = issue["projectItems"]
        for n in page["nodes"]:
            if n["project"]["id"] == project_id:
                return {"node_id": issue["id"], "id": n["id"], "values": _values(n["fieldValues"]["nodes"])}
        if not page["pageInfo"]["hasNextPage"]:
            return {"node_id": issue["id"], "id": None, "values": {}}
        after = page["pageInfo"]["endCursor"]


LAYOUTS = ("board", "table", "roadmap")
_NAMES = "nodes { ... on ProjectV2FieldCommon { name } }"


def field_ids(core, org, project):
    """{field name: (database id, node id)} of every field a view can use. REST takes the database id, GraphQL the node id.
    The node id is None for a field GraphQL does not list (Type): it can then only be set when a view is created, and never read back."""
    q = (
        "query FieldIds($id: ID!) { node(id: $id) { ... on ProjectV2 { fields(first: 100) { nodes { "
        "... on ProjectV2FieldCommon { id name } } } } } }"
    )
    known = {f["name"]: f["id"] for f in core.graphql(q, {"id": project["id"]})["node"]["fields"]["nodes"] if f}
    rows = core.rest("GET", f"/orgs/{org}/projectsV2/{project['number']}/fields?per_page=100")
    return {f["name"]: (f["id"], known.get(f["name"])) for f in rows}


def _layout(layout):
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}, not {layout!r}")
    return layout


def create_view(core, org, project, name, view, ids):
    """A project view (REST). `view`: {layout, filter, fields, sort: [(field, asc|desc)], group, columns}; `ids` is from field_ids.
    Only this call can set sort, group and columns: GitHub has no way to change them on a view that exists. The fields show in the project's order."""

    def db(field):
        return ids[field][0]

    body = {
        "name": name,
        "layout": _layout(view["layout"]),
        "filter": view["filter"],
        "visible_fields": [db(f) for f in view["fields"]],
        "sort_by": [[db(f), direction] for f, direction in view["sort"]],
    }
    if view["group"]:
        body["group_by"] = [db(view["group"])]
    if view["columns"]:
        body["vertical_group_by"] = [db(view["columns"])]
    return core.rest("POST", f"/orgs/{org}/projectsV2/{project['number']}/views", body)


def update_view(core, view_id, layout, filter, field_ids=None):
    """Set an existing view's layout and filter, and its fields when `field_ids` (node ids) is given."""
    q = "mutation UpdateView($input: UpdateProjectV2ViewInput!) { updateProjectV2View(input: $input) { projectV2View { id } } }"
    inp = {"viewId": view_id, "layout": f"{_layout(layout).upper()}_LAYOUT", "filter": filter}
    if field_ids:
        inp["configuration"] = {"visibleFieldIds": field_ids}
    return core.graphql(q, {"input": inp})["updateProjectV2View"]["projectV2View"]


def views(core, project_id):
    """Every view, in the shape create_view takes, with id, number and name. A field GraphQL does not list (Type) is left out."""
    q = (
        "query ProjectViews($id: ID!) { node(id: $id) { ... on ProjectV2 { views(first: 50) { nodes { id number name layout filter "
        "configuration { visibleFields(first: 50) { @@ } } groupByFields(first: 5) { @@ } verticalGroupByFields(first: 5) { @@ } "
        "sortByFields(first: 5) { nodes { direction field { ... on ProjectV2FieldCommon { name } } } } } } } } }"
    ).replace("@@", _NAMES)

    def first(connection):
        return next((f["name"] for f in connection["nodes"] if f), None)

    return [
        {
            "id": v["id"],
            "number": v["number"],
            "name": v["name"],
            "layout": v["layout"].removesuffix("_LAYOUT").lower(),
            "filter": v["filter"],
            "fields": [f["name"] for f in v["configuration"]["visibleFields"]["nodes"] if f],
            "sort": [(s["field"]["name"], s["direction"].lower()) for s in v["sortByFields"]["nodes"] if s["field"]],
            "group": first(v["groupByFields"]),
            "columns": first(v["verticalGroupByFields"]),
        }
        for v in core.graphql(q, {"id": project_id})["node"]["views"]["nodes"]
    ]


def workflows(core, project_id):
    """The project's built-in workflows: {name, enabled}. GitHub lets a person turn one off, not the API."""
    q = "query ProjectWorkflows($id: ID!) { node(id: $id) { ... on ProjectV2 { workflows(first: 50) { nodes { name enabled } } } } }"
    return core.graphql(q, {"id": project_id})["node"]["workflows"]["nodes"]
