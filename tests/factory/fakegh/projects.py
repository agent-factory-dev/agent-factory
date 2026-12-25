"""Fake org projects for FakeServer: projects, items and views (GraphQL, in memory). Project fields are in fields.py."""


def install(server):
    server.orgs = {"lab": "O_lab"}  # org login -> node id; tests add more
    server.projects = {}  # project id -> {id, number, title, owner, fields: {id: field}, items: {id: item}, views: [..]}
    server.seq = {"n": 0}

    def nid(prefix):
        server.seq["n"] += 1
        return f"{prefix}_{server.seq['n']}"

    server.nid = nid

    def org_id(srv, v):
        if v["login"] not in srv.orgs:
            raise LookupError(f"Could not resolve to an Organization with the login of '{v['login']}'.")
        return {"organization": {"id": srv.orgs[v["login"]]}}

    def card(p):
        return {k: p[k] for k in ("id", "number", "title", "url", "closed")}

    def create(srv, v):
        inp = v["input"]
        if inp["ownerId"] not in srv.orgs.values():
            raise LookupError("Could not resolve to a node with the global id of the owner.")
        number = 1 + sum(1 for p in srv.projects.values() if p["owner"] == inp["ownerId"])
        pid = nid("PVT")
        srv.projects[pid] = {
            "id": pid, "number": number, "title": inp["title"], "owner": inp["ownerId"], "closed": False,
            "url": f"https://github.com/orgs/x/projects/{number}", "fields": {}, "items": {}, "views": [],
            # as on a real new project: the workflows GitHub turns on by itself
            "workflows": [{"name": n, "enabled": on} for n, on in (("Auto-add sub-issues to project", True), ("Item added to project", False), ("Item closed", True), ("Pull request merged", True))],
        }  # fmt: skip
        # a new project already has a Status field, as on GitHub; the board build reshapes it
        status = {"id": nid("PVTF"), "name": "Status", "dataType": "SINGLE_SELECT", "options": []}
        for name in ("Todo", "In Progress", "Done"):
            status["options"].append({"id": nid("OPT"), "name": name, "color": "GRAY", "description": ""})
        srv.projects[pid]["fields"][status["id"]] = status
        return {"createProjectV2": {"projectV2": card(srv.projects[pid])}}

    def list_projects(srv, v):
        owner = srv.orgs[v["login"]]
        rows = [card(p) for p in srv.projects.values() if p["owner"] == owner]
        start = int(v["after"]) if v.get("after") else 0
        more = start + srv.page_size < len(rows)
        page = {"nodes": rows[start : start + srv.page_size], "pageInfo": {"hasNextPage": more, "endCursor": str(start + srv.page_size)}}
        return {"organization": {"projectsV2": page}}

    def project(srv, pid):
        if pid not in srv.projects:
            raise LookupError(f"Could not resolve to a ProjectV2 with the id '{pid}'.")
        return srv.projects[pid]

    def add_item(srv, v):
        inp = v["input"]
        p = project(srv, inp["projectId"])
        issue = next((i for i in srv.issues.values() if i["node_id"] == inp["contentId"]), None)
        if not issue:
            raise LookupError(f"Could not resolve to a node with the global id of '{inp['contentId']}'.")
        existing = next((i for i in p["items"].values() if i["content"] == inp["contentId"]), None)
        if not existing:  # adding an issue already on the project returns its item
            existing = {"id": nid("PVTI"), "content": inp["contentId"], "values": {}}
            p["items"][existing["id"]] = existing
        return {"addProjectV2ItemById": {"item": {"id": existing["id"]}}}

    def field_values(p, it):
        fvs = []
        for fid, val in it["values"].items():
            f = p["fields"][fid]
            key = {"SINGLE_SELECT": "name", "TEXT": "text", "NUMBER": "number", "DATE": "date"}[f["dataType"]]
            shown = next(o["name"] for o in f["options"] if o["id"] == val) if key == "name" else val
            fvs.append({key: shown, "field": {"name": f["name"]}})
        return fvs

    def issue_item(srv, v):
        issue = srv.issues.get((f"{v['owner']}/{v['name']}", v["number"]))
        if not issue:
            raise LookupError(f"Could not resolve to an Issue with the number of {v['number']}.")
        rows = [(p, it) for p in srv.projects.values() for it in p["items"].values() if it["content"] == issue["node_id"]]
        start = int(v["after"]) if v.get("after") else 0
        nodes = [
            {"id": it["id"], "project": {"id": p["id"]}, "fieldValues": {"nodes": field_values(p, it)}}
            for p, it in rows[start : start + srv.page_size]
        ]
        more = start + srv.page_size < len(rows)
        page = {"nodes": nodes, "pageInfo": {"hasNextPage": more, "endCursor": str(start + srv.page_size)}}
        return {"repository": {"issue": {"id": issue["node_id"], "projectItems": page}}}

    def items(srv, v):
        p = project(srv, v["id"])
        rows = list(p["items"].values())
        start = int(v["after"]) if v.get("after") else 0
        page = rows[start : start + srv.page_size]
        nodes = []
        for it in page:
            repo, issue = next(((r, i) for (r, _), i in srv.issues.items() if i["node_id"] == it["content"]))
            nodes.append({
                "id": it["id"],
                "content": {
                    "id": issue["node_id"], "number": issue["number"], "issueType": issue["type"], "repository": {"nameWithOwner": repo},
                },
                "fieldValues": {"nodes": field_values(p, it)},
            })  # fmt: skip
        more = start + srv.page_size < len(rows)
        return {"node": {"items": {"nodes": nodes, "pageInfo": {"hasNextPage": more, "endCursor": str(start + srv.page_size)}}}}

    BUILT_IN = ("Title", "Type", "Assignees", "Linked pull requests", "Parent issue")

    def field_rows(p):
        """Every field with a made-up database id: the built-in ones, then the project's own. GraphQL never reports Type (seen live)."""
        rows = [(f"PVTF_{n}", n) for n in BUILT_IN] + [(f["id"], f["name"]) for f in p["fields"].values()]
        return [{"id": fid, "databaseId": 9000 + i, "name": n} for i, (fid, n) in enumerate(rows)]

    def field_ids(srv, v):
        return {"node": {"fields": {"nodes": [f for f in field_rows(project(srv, v["id"])) if f["name"] != "Type"]}}}

    def by_number(srv, org, number):
        return next((p for p in srv.projects.values() if p["owner"] == srv.orgs.get(org) and p["number"] == int(number)), None)

    def rest_fields(srv, m, body, query, headers):
        p = by_number(srv, m[1], m[2])
        if not p:
            return 404, {"message": "Not Found"}
        shown = {f["id"]: {"issue_field_id": f["issue"]} for f in p["fields"].values() if f.get("issue")}  # only issue fields have the key
        return 200, [{"id": f["databaseId"], "node_id": f["id"], "name": f["name"], **shown.get(f["id"], {})} for f in field_rows(p)]

    def create_view(srv, m, body, query, headers):
        p = by_number(srv, m[1], m[2])
        if not p:
            return 404, {"message": "Not Found"}
        ids = {f["databaseId"]: f["name"] for f in field_rows(p)}
        used = [*body["visible_fields"], *(f for f, _ in body["sort_by"]), *body.get("group_by", []), *body.get("vertical_group_by", [])]
        if body["layout"] not in ("board", "table", "roadmap") or any(f not in ids for f in used):
            return 400, {"message": "Field validation errors"}
        view = {
            "id": nid("PVTV"), "number": 1 + len(p["views"]), "name": body["name"], "layout": f"{body['layout'].upper()}_LAYOUT",
            "filter": body.get("filter"), "fields": [n for f, n in ids.items() if f in body["visible_fields"]],  # in the project's order
            "sort": [(ids[f], d.upper()) for f, d in body["sort_by"]],
            "group": [ids[f] for f in body.get("group_by", [])], "columns": [ids[f] for f in body.get("vertical_group_by", [])],
        }  # fmt: skip
        p["views"].append(view)
        return 201, {"id": view["number"], "node_id": view["id"], "name": view["name"]}

    def update_view(srv, v):
        inp = v["input"]
        p, view = next(((p, w) for p in srv.projects.values() for w in p["views"] if w["id"] == inp["viewId"]), (None, None))
        if not view:
            raise LookupError(f"Could not resolve to a node with the global id of '{inp['viewId']}'.")
        names = {f["id"]: f["name"] for f in field_rows(p)}
        view.update(layout=inp["layout"], filter=inp["filter"])
        if "configuration" in inp:
            shown = [names[f] for f in inp["configuration"]["visibleFieldIds"]]
            if "Type" in shown:
                raise LookupError("Visible fields must be available in the view.")
            view["fields"] = shown
        return {"updateProjectV2View": {"projectV2View": {"id": view["id"]}}}

    def views(srv, v):
        def named(names):
            return {"nodes": [{"name": n} for n in names if n != "Type"]}

        nodes = [
            {
                **{k: w[k] for k in ("id", "number", "name", "layout", "filter")},
                "configuration": {"visibleFields": named(w["fields"])},
                "groupByFields": named(w["group"]),
                "verticalGroupByFields": named(w["columns"]),
                "sortByFields": {"nodes": [{"direction": d, "field": {"name": n}} for n, d in w["sort"]]},
            }
            for w in project(srv, v["id"])["views"]
        ]
        return {"node": {"views": {"nodes": nodes}}}

    def workflows(srv, v):
        return {"node": {"workflows": {"nodes": project(srv, v["id"])["workflows"]}}}

    server.route("GET", r"/orgs/([\w.-]+)/projectsV2/(\d+)/fields", rest_fields)
    server.route("POST", r"/orgs/([\w.-]+)/projectsV2/(\d+)/views", create_view)
    server.page_size = 100  # tests lower it to exercise paging
    server.project = lambda pid: project(server, pid)
    server.graphql_handlers += [
        ("OrgId", org_id),
        ("CreateProject(", create),
        ("OrgProjects", list_projects),
        ("AddItem", add_item),
        ("ProjectItems", items),
        ("IssueItem", issue_item),
        ("FieldIds", field_ids),
        ("UpdateView", update_view),
        ("ProjectWorkflows", workflows),
        ("ProjectViews", views),
    ]  # fmt: skip
