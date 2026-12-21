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
        }  # fmt: skip
        # a new project already has a Status field, as on GitHub; D12 reshapes it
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
                "content": {"id": issue["node_id"], "number": issue["number"], "repository": {"nameWithOwner": repo}},
                "fieldValues": {"nodes": field_values(p, it)},
            })  # fmt: skip
        more = start + srv.page_size < len(rows)
        return {"node": {"items": {"nodes": nodes, "pageInfo": {"hasNextPage": more, "endCursor": str(start + srv.page_size)}}}}

    def create_view(srv, v):
        inp = v["input"]
        p = project(srv, inp["projectId"])
        if inp["layout"] not in ("BOARD_LAYOUT", "TABLE_LAYOUT", "ROADMAP_LAYOUT"):
            raise LookupError("Variable $input of type CreateProjectV2ViewInput! was provided invalid value for layout")
        view = {"id": nid("PVTV"), "name": inp["name"], "layout": inp["layout"], "filter": inp.get("filter")}
        p["views"].append(view)
        return {"createProjectV2View": {"projectV2View": view}}

    def views(srv, v):
        return {"node": {"views": {"nodes": list(project(srv, v["id"])["views"])}}}

    server.page_size = 100  # tests lower it to exercise paging
    server.project = lambda pid: project(server, pid)
    server.graphql_handlers += [
        ("OrgId", org_id),
        ("CreateProject(", create),
        ("OrgProjects", list_projects),
        ("AddItem", add_item),
        ("ProjectItems", items),
        ("IssueItem", issue_item),
        ("CreateView", create_view),
        ("ProjectViews", views),
    ]  # fmt: skip
