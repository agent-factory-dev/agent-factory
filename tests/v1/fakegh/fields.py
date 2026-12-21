"""Fake project fields (GraphQL) and issue fields (REST) for FakeServer. Keeps project field values and issue field values."""

import re

from tests.v1.fakegh.hierarchy import page

TYPES = ("TEXT", "NUMBER", "DATE", "SINGLE_SELECT")


def install(server):
    server.issue_fields = {}  # org -> [field dicts {id, name, data_type, options}]
    server.issue_field_values = {}  # (repo, number) -> {field id: value}

    def view(f):
        out = {"id": f["id"], "name": f["name"], "dataType": f["dataType"]}
        if f["dataType"] == "SINGLE_SELECT":
            out["options"] = [dict(o) for o in f["options"]]
        return out

    def options(srv, specs):
        names = [s["name"] for s in specs]
        if len(set(names)) != len(names):
            raise LookupError("Duplicate option names")
        for s in specs:
            if not s.get("color") or s.get("description") is None:
                raise LookupError("singleSelectOptions need a name, color and description")
        return specs

    def list_fields(srv, v):
        return {"node": {"fields": {"nodes": [view(f) for f in srv.project(v["id"])["fields"].values()]}}}

    def create_field(srv, v):
        inp = v["input"]
        p = srv.project(inp["projectId"])
        if inp["dataType"] not in TYPES:
            raise LookupError(f"invalid dataType {inp['dataType']}")
        if any(f["name"].lower() == inp["name"].lower() for f in p["fields"].values()):
            raise LookupError("Name has already been taken")
        f = {"id": srv.nid("PVTF"), "name": inp["name"], "dataType": inp["dataType"], "options": []}
        if f["dataType"] == "SINGLE_SELECT":
            f["options"] = [{"id": srv.nid("OPT"), **o} for o in options(srv, inp.get("singleSelectOptions", []))]
        p["fields"][f["id"]] = f
        return {"createProjectV2Field": {"projectV2Field": view(f)}}

    def update_field(srv, v):
        inp = v["input"]
        f = next((f for p in srv.projects.values() for fid, f in p["fields"].items() if fid == inp["fieldId"]), None)
        if not f or f["dataType"] != "SINGLE_SELECT":
            raise LookupError("not a single-select field")
        old = {o["name"]: o["id"] for o in f["options"]}
        # assumption (proved live in D11): an option kept by name keeps its id, so item values survive
        f["options"] = [{"id": old.get(o["name"]) or srv.nid("OPT"), **o} for o in options(srv, inp["singleSelectOptions"])]
        return {"updateProjectV2Field": {"projectV2Field": view(f)}}

    def set_value(srv, v):
        inp = v["input"]
        p = srv.project(inp["projectId"])
        item, f, val = p["items"].get(inp["itemId"]), p["fields"].get(inp["fieldId"]), inp["value"]
        if not item or not f:
            raise LookupError("Could not resolve the item or field")
        key = {"SINGLE_SELECT": "singleSelectOptionId", "TEXT": "text", "NUMBER": "number", "DATE": "date"}[f["dataType"]]
        if list(val) != [key]:
            raise LookupError(f"a {f['dataType']} field takes {key}")
        x = val[key]
        if key == "singleSelectOptionId" and x not in [o["id"] for o in f["options"]]:
            raise LookupError("option does not belong to this field")
        if key == "number" and not isinstance(x, int | float):
            raise LookupError("number must be a number")
        if key == "date" and not re.fullmatch(r"\d{4}-\d\d-\d\d", x):
            raise LookupError("date must be YYYY-MM-DD")
        item["values"][f["id"]] = x
        return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": item["id"]}}}

    def clear_value(srv, v):
        inp = v["input"]
        p = srv.project(inp["projectId"])
        item = p["items"].get(inp["itemId"])
        if not item or inp["fieldId"] not in p["fields"]:
            raise LookupError("Could not resolve the item or field")
        item["values"].pop(inp["fieldId"], None)
        return {"clearProjectV2ItemFieldValue": {"projectV2Item": {"id": item["id"]}}}

    server.graphql_handlers += [
        ("ClearValue", clear_value),
        ("ProjectFields", list_fields),
        ("CreateField", create_field),
        ("UpdateField", update_field),
        ("SetValue", set_value),
    ]  # fmt: skip

    ORG = r"/orgs/([\w.-]+)"
    REPO = r"/repos/([\w.-]+/[\w.-]+)"

    def list_issue_fields(srv, m, body, query, headers):
        return 200, page(srv.issue_fields.get(m[1], []), query)

    def create_issue_field(srv, m, body, query, headers):
        if body["data_type"] not in ("text", "number", "date", "single_select"):
            return 422, {"message": "Validation Failed"}
        f = {"id": srv.nid("IF"), "name": body["name"], "data_type": body["data_type"], "options": body.get("options", [])}
        srv.issue_fields.setdefault(m[1], []).append(f)
        return 201, f

    def set_issue_values(srv, m, body, query, headers):
        issue = srv.issues.get((m[1], int(m[2])))
        if not issue:
            return 404, {"message": "Not Found"}
        org = m[1].split("/")[0]
        known = {f["id"]: f for f in srv.issue_fields.get(org, [])}
        store = srv.issue_field_values.setdefault((m[1], int(m[2])), {})
        for fv in body["issue_field_values"]:
            f = known.get(fv["field_id"])
            if not f:
                return 422, {"message": f"unknown issue field {fv['field_id']}"}
            if f["data_type"] == "single_select" and fv["value"] not in [o["name"] for o in f["options"]]:
                return 422, {"message": f"{fv['value']!r} is not an option of {f['name']}"}
            store[fv["field_id"]] = fv["value"]
        return 200, [{"field_id": k, "value": v} for k, v in store.items()]

    def get_issue_values(srv, m, body, query, headers):
        if (m[1], int(m[2])) not in srv.issues:
            return 404, {"message": "Not Found"}
        return 200, [{"field_id": k, "value": v} for k, v in srv.issue_field_values.get((m[1], int(m[2])), {}).items()]

    server.route("GET", ORG + "/issue-fields", list_issue_fields)
    server.route("POST", ORG + "/issue-fields", create_issue_field)
    server.route("POST", REPO + r"/issues/(\d+)/issue-field-values", set_issue_values)
    server.route("GET", REPO + r"/issues/(\d+)/issue-field-values", get_issue_values)
