"""Project fields (GraphQL) and issue fields (REST). Status, Since, Rounds, Worker are project fields; Priority, Size, Block reason,
Source, Impact, Confidence, Value are issue fields (SPEC 'Board')."""

from lib.v1.gh.hierarchy import paged

DATA_TYPES = ("TEXT", "NUMBER", "DATE", "SINGLE_SELECT")
_FIELD = "id name dataType options { id name color description }"


def list_project_fields(core, project_id):
    q = (
        "query ProjectFields($id: ID!) { node(id: $id) { ... on ProjectV2 { fields(first: 100) { nodes { "
        "... on ProjectV2Field { id name dataType } ... on ProjectV2IterationField { id name dataType } "
        "... on ProjectV2SingleSelectField { @@ } } } } } }".replace("@@", _FIELD)
    )
    return [f for f in core.graphql(q, {"id": project_id})["node"]["fields"]["nodes"] if f.get("id")]


def create_project_field(core, project_id, name, data_type, options=None):
    """A new project field. For SINGLE_SELECT give `options` (names). GitHub requires a colour and description per option."""
    if data_type not in DATA_TYPES:
        raise ValueError(f"data_type must be one of {DATA_TYPES}, not {data_type!r}")
    inp = {"projectId": project_id, "dataType": data_type, "name": name}
    if data_type == "SINGLE_SELECT":
        inp["singleSelectOptions"] = [{"name": o, "color": "GRAY", "description": ""} for o in options or []]
    elif options:
        raise ValueError("only a SINGLE_SELECT field has options")
    q = "mutation CreateField($input: CreateProjectV2FieldInput!) { createProjectV2Field(input: $input) { projectV2Field { ... on ProjectV2Field { id name dataType } ... on ProjectV2SingleSelectField { @@ } } } }".replace(
        "@@", _FIELD
    )
    return core.graphql(q, {"input": inp})["createProjectV2Field"]["projectV2Field"]


def set_options(core, project_id, field_id, names):
    """Make a single-select field's options exactly `names`, in order (a new project's Status starts as Todo/In Progress/Done).
    Options kept by name keep their colour and description; whether GitHub keeps their ids is unproven (docs/v1/github-limits.md)."""
    field = next((f for f in list_project_fields(core, project_id) if f["id"] == field_id), None)
    if not field or field.get("dataType") != "SINGLE_SELECT":
        raise ValueError(f"{field_id} is not a single-select field of {project_id}")
    old = {o["name"]: o for o in field["options"]}
    want = [
        {"name": n, "color": old[n]["color"], "description": old[n]["description"]}
        if n in old
        else {"name": n, "color": "GRAY", "description": ""}
        for n in dict.fromkeys(names)
    ]
    if [o["name"] for o in field["options"]] == [o["name"] for o in want]:
        return field
    q = "mutation UpdateField($input: UpdateProjectV2FieldInput!) { updateProjectV2Field(input: $input) { projectV2Field { ... on ProjectV2SingleSelectField { @@ } } } }".replace(
        "@@", _FIELD
    )
    return core.graphql(q, {"input": {"fieldId": field_id, "singleSelectOptions": want}})["updateProjectV2Field"]["projectV2Field"]


def add_options(core, project_id, field_id, names):
    """Add options, keeping the existing ones and their order. Names already there are skipped."""
    field = next((f for f in list_project_fields(core, project_id) if f["id"] == field_id), None)
    have = [o["name"] for o in field["options"]] if field and field.get("dataType") == "SINGLE_SELECT" else []
    return set_options(core, project_id, field_id, have + list(names))


def set_item_value(core, project_id, item_id, field, value):
    """Write one project field value. `field` is a dict from list_project_fields; `value` is an option NAME for single-select, else text/number/date string."""
    kind = field["dataType"]
    if kind == "SINGLE_SELECT":
        opt = next((o["id"] for o in field["options"] if o["name"] == value), None)
        if opt is None:
            raise ValueError(f"{field['name']} has no option {value!r}")
        v = {"singleSelectOptionId": opt}
    elif kind == "NUMBER":
        v = {"number": float(value)}
    elif kind == "DATE":
        v = {"date": str(value)}
    elif kind == "TEXT":
        v = {"text": str(value)}
    else:
        raise ValueError(f"cannot write a {kind} field")
    q = "mutation SetValue($input: UpdateProjectV2ItemFieldValueInput!) { updateProjectV2ItemFieldValue(input: $input) { projectV2Item { id } } }"
    inp = {"projectId": project_id, "itemId": item_id, "fieldId": field["id"], "value": v}
    return core.graphql(q, {"input": inp})["updateProjectV2ItemFieldValue"]["projectV2Item"]["id"]


def clear_item_value(core, project_id, item_id, field):
    """Empty one project field of an item."""
    q = "mutation ClearValue($input: ClearProjectV2ItemFieldValueInput!) { clearProjectV2ItemFieldValue(input: $input) { projectV2Item { id } } }"
    inp = {"projectId": project_id, "itemId": item_id, "fieldId": field["id"]}
    return core.graphql(q, {"input": inp})["clearProjectV2ItemFieldValue"]["projectV2Item"]["id"]


# Issue fields: org-level fields whose values sit on the issue itself. REST shape follows the call named in the D10 Promise;
# it is unproven against live GitHub until D11's smoke (docs/v1/github-limits.md).


def list_issue_fields(core, org):
    return paged(core, f"/orgs/{org}/issue-fields")


def create_issue_field(core, org, name, data_type, options=None):
    body = {"name": name, "data_type": data_type}
    if options:
        body["options"] = [{"name": o} for o in options]
    return core.rest("POST", f"/orgs/{org}/issue-fields", body)


def set_issue_field_values(core, repo, number, values):
    """Set issue fields on an issue. `values` maps field id -> value (an option name for single-select). Returns the issue's values."""
    body = {"issue_field_values": [{"field_id": k, "value": v} for k, v in values.items()]}
    return core.rest("POST", f"/repos/{repo}/issues/{number}/issue-field-values", body)


def get_issue_field_values(core, repo, number):
    return core.rest("GET", f"/repos/{repo}/issues/{number}/issue-field-values")
