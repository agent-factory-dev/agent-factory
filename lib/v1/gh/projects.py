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


def items(core, project_id):
    """Every item: {id, issue: {id, number, repo}, values: {field name: value}}. Single-select values are the option's name."""
    q = (
        "query ProjectItems($id: ID!, $after: String) { node(id: $id) { ... on ProjectV2 { items(first: 100, after: $after) { "
        "nodes { id content { ... on Issue { id number repository { nameWithOwner } } } "
        "fieldValues(first: 50) { nodes { "
        "... on ProjectV2ItemFieldSingleSelectValue { name field { ... on ProjectV2FieldCommon { name } } } "
        "... on ProjectV2ItemFieldTextValue { text field { ... on ProjectV2FieldCommon { name } } } "
        "... on ProjectV2ItemFieldNumberValue { number field { ... on ProjectV2FieldCommon { name } } } "
        "... on ProjectV2ItemFieldDateValue { date field { ... on ProjectV2FieldCommon { name } } } } } } "
        "pageInfo { hasNextPage endCursor } } } } }"
    )
    out, after = [], None
    while True:
        page = core.graphql(q, {"id": project_id, "after": after})["node"]["items"]
        for n in page["nodes"]:
            c = n.get("content") or {}
            values = {}
            for v in n["fieldValues"]["nodes"]:
                key = next((k for k in ("name", "text", "number", "date") if v.get(k) is not None), None)
                if key:
                    values[v["field"]["name"]] = v[key]
            issue = {"id": c.get("id"), "number": c.get("number"), "repo": (c.get("repository") or {}).get("nameWithOwner")}
            out.append({"id": n["id"], "issue": issue, "values": values})
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


LAYOUTS = ("BOARD_LAYOUT", "TABLE_LAYOUT", "ROADMAP_LAYOUT")


def create_view(core, project_id, name, layout, filter=None):
    """A project view. `filter` is the view's filter text (e.g. 'status:Ready'); whether GitHub honours it is unproven (docs/v1/github-limits.md)."""
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}, not {layout!r}")
    inp = {"projectId": project_id, "name": name, "layout": layout}
    if filter:
        inp["filter"] = filter
    q = "mutation CreateView($input: CreateProjectV2ViewInput!) { createProjectV2View(input: $input) { projectV2View { id name layout filter } } }"
    return core.graphql(q, {"input": inp})["createProjectV2View"]["projectV2View"]


def views(core, project_id):
    q = "query ProjectViews($id: ID!) { node(id: $id) { ... on ProjectV2 { views(first: 50) { nodes { id name layout filter } } } } }"
    return core.graphql(q, {"id": project_id})["node"]["views"]["nodes"]
