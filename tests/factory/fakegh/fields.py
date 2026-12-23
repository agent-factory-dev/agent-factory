"""Fake project fields (GraphQL) and issue fields (REST) for FakeServer. Keeps project field values and issue field values."""

import re

from tests.factory.fakegh.hierarchy import page

TYPES = ("TEXT", "NUMBER", "DATE", "SINGLE_SELECT")
RESERVED = ("repo", "repository", "title", "assignees", "labels", "milestone", "reviewers")  # "repo" seen live (D12); the rest built in


def install(server):
    server.issue_fields = {}  # org -> [field dicts {id, name, data_type, options}]
    server.as_app = False  # True: refuse what the factory's App has no permission for
    server.issue_field_values = {}  # (repo, number) -> {field id: value}

    def view(f):
        out = {"id": f["id"], "name": f["name"], "dataType": f["dataType"], "isIssueField": bool(f.get("issue"))}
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
        if inp["name"].lower() in RESERVED:
            raise LookupError("Name cannot have a reserved value")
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
        # GitHub's rule: an option sent with its id stays; one sent without is new, and items on the old one lose their value
        f["options"] = [{"id": srv.nid("OPT"), **o} for o in options(srv, inp["singleSelectOptions"])]
        kept = {o["id"] for o in f["options"]}
        for p in srv.projects.values():
            for item in p["items"].values():
                if f["id"] in item["values"] and item["values"][f["id"]] not in kept:
                    del item["values"][f["id"]]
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

    def show_issue_field(srv, v):
        p = srv.project(v["input"]["projectId"])
        f = next((f for fs in srv.issue_fields.values() for f in fs if f["node_id"] == v["input"]["issueFieldId"]), None)
        if not f or any(x["name"] == f["name"] for x in p["fields"].values()):
            raise LookupError("no such issue field, or it is already on the project")
        shown = [{"id": srv.nid("OPT"), "name": o["name"], "color": "GRAY", "description": ""} for o in f["options"]]
        fid = srv.nid("PVTF")
        p["fields"][fid] = {"id": fid, "name": f["name"], "dataType": f["data_type"].upper(), "options": shown, "issue": f["id"]}
        return {"createProjectV2IssueField": {"clientMutationId": None}}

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
        ("ShowIssueField", show_issue_field),
    ]  # fmt: skip

    ORG = r"/orgs/([\w.-]+)"
    REPO = r"/repos/([\w.-]+/[\w.-]+)"

    def list_issue_fields(srv, m, body, query, headers):
        if srv.as_app:  # seen live (D49)
            return 403, {"message": "Resource not accessible by integration"}
        return 200, page(srv.issue_fields.get(m[1], []), query)

    def create_issue_field(srv, m, body, query, headers):
        if body["data_type"] not in ("text", "number", "date", "single_select"):
            return 422, {"message": "Validation Failed"}
        f = {"id": srv.nid("IF"), "node_id": srv.nid("IFN"), "name": body["name"], "data_type": body["data_type"], "options": []}
        f["description"] = body.get("description")
        if (body["data_type"] == "single_select") != bool(body.get("options")) or not issue_options(srv, f, body.get("options") or []):
            return 422, {"message": "Validation Failed"}
        srv.issue_fields.setdefault(m[1], []).append(f)
        return 200, f

    def issue_options(srv, f, specs):
        """Replace the options, as GitHub does: colour and priority are required, an id must be one the field has. False = refused."""
        known = {o["id"] for o in f["options"]}
        if any(not s.get("name") or not s.get("color") or not s.get("priority") for s in specs):
            return False
        if any("id" in s and s["id"] not in known for s in specs) or len({s["name"] for s in specs}) != len(specs):
            return False
        rows = [{"id": srv.nid("IFO"), "description": None, **s} for s in specs]
        f["options"] = sorted(rows, key=lambda o: o["name"])  # listed by name, not by priority
        return True

    def update_issue_field(srv, m, body, query, headers):
        f = next((f for f in srv.issue_fields.get(m[1], []) if str(f["id"]) == m[2]), None)
        if not f:
            return 404, {"message": "Not Found"}
        if "options" in body and not issue_options(srv, f, body["options"]):
            return 422, {"message": "Validation Failed"}
        f["description"] = body.get("description", f["description"])
        return 200, f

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

    def values_of(issue):
        """An issue's values as a read gives them: for a single-select the option is in `single_select_option`, and `value` is its id."""
        known = {f["id"]: f for fs in server.issue_fields.values() for f in fs}
        out = []
        for k, v in server.issue_field_values.get(issue, {}).items():
            row = {"issue_field_id": k, "data_type": known[k]["data_type"], "value": v}
            option = next((o for o in known[k]["options"] if o["name"] == v), None)
            if option:
                row |= {"value": option["id"], "single_select_option": {"id": option["id"], "name": v}}
            out.append(row)
        return out

    server.values_of = values_of

    def get_issue_values(srv, m, body, query, headers):
        if (m[1], int(m[2])) not in srv.issues:
            return 404, {"message": "Not Found"}
        return 200, values_of((m[1], int(m[2])))

    def clear_issue_value(srv, m, body, query, headers):
        store = srv.issue_field_values.get((m[1], int(m[2])), {})
        hit = next((k for k in store if str(k) == m[3]), None)
        if hit is None:
            return 404, {"message": "Not Found"}
        del store[hit]
        return 204, {}

    server.route("GET", ORG + "/issue-fields", list_issue_fields)
    server.route("POST", ORG + "/issue-fields", create_issue_field)
    server.route("PATCH", ORG + r"/issue-fields/(\w+)", update_issue_field)
    server.route("POST", REPO + r"/issues/(\d+)/issue-field-values", set_issue_values)
    server.route("GET", REPO + r"/issues/(\d+)/issue-field-values", get_issue_values)
    server.route("DELETE", REPO + r"/issues/(\d+)/issue-field-values/(\w+)", clear_issue_value)
