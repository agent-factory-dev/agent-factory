"""Fake org issue types, sub-issue links and blocked-by dependencies for FakeServer (in memory)."""

MAX_TYPES = 25


def page(rows, query):
    """What GitHub does with ?per_page=&page= (default 30 per page)."""
    q = dict(kv.split("=") for kv in query.split("&") if kv)
    per, n = int(q.get("per_page", 30)), int(q.get("page", 1))
    return rows[(n - 1) * per : n * per]


def install(server):
    server.issue_types = {}  # org -> [type dicts]
    server.sub_links = []  # (repo, parent number, child issue id), in order
    server.dependencies = []  # (repo, number, blocker issue id)

    ORG = r"/orgs/([\w.-]+)"
    REPO = r"/repos/([\w.-]+/[\w.-]+)"

    def types(srv, m, body, query, headers):
        return 200, page(srv.issue_types.get(m[1], []), query)

    def new_type(srv, m, body, query, headers):
        have = srv.issue_types.setdefault(m[1], [])
        if any(t["name"].lower() == body["name"].lower() for t in have):
            return 422, {"message": "Name has already been taken"}
        if len(have) >= MAX_TYPES:
            return 422, {"message": "Maximum number of issue types reached"}
        t = {
            "id": srv.nid("IT"),
            "name": body["name"],
            "description": body.get("description", ""),
            "color": body.get("color"),
            "is_enabled": True,
        }
        have.append(t)
        return 201, t

    def put_type(srv, m, body, query, headers):
        t = next((t for t in srv.issue_types.get(m[1], []) if t["id"] == m[2]), None)
        if not t:
            return 404, {"message": "Not Found"}
        if not body.get("name") or "is_enabled" not in body:
            return 422, {"message": "Validation Failed"}
        t.update(body)
        return 200, t

    def issue(srv, repo, number):
        return srv.issues.get((repo, int(number)))

    def by_id(srv, iid):
        return next((i for i in srv.issues.values() if i["id"] == iid), None)

    def add_sub(srv, m, body, query, headers):
        parent, child = issue(srv, m[1], m[2]), by_id(srv, body["sub_issue_id"])
        if not parent or not child:
            return 404, {"message": "Not Found"}
        if parent is child or any(c == child["id"] for r, n, c in srv.sub_links if r == m[1] and n == parent["number"]):
            return 422, {"message": "Sub-issue already added or is the parent"}
        if any(c == child["id"] for _, _, c in srv.sub_links):
            return 422, {"message": "Issue already has a parent"}
        srv.sub_links.append((m[1], parent["number"], child["id"]))
        return 201, parent

    def list_sub(srv, m, body, query, headers):
        if not issue(srv, m[1], m[2]):
            return 404, {"message": "Not Found"}
        return 200, page([by_id(srv, c) for r, n, c in srv.sub_links if r == m[1] and n == int(m[2])], query)

    def rm_sub(srv, m, body, query, headers):
        link = next((x for x in srv.sub_links if x[0] == m[1] and x[1] == int(m[2]) and x[2] == body["sub_issue_id"]), None)
        if not link:
            return 404, {"message": "Not Found"}
        srv.sub_links.remove(link)
        return 200, issue(srv, m[1], m[2])

    def add_dep(srv, m, body, query, headers):
        me, blocker = issue(srv, m[1], m[2]), by_id(srv, body["issue_id"])
        if not me or not blocker:
            return 404, {"message": "Not Found"}
        if blocker is me or (m[1], me["number"], blocker["id"]) in srv.dependencies:
            return 422, {"message": "Dependency already exists or is self-referential"}
        srv.dependencies.append((m[1], me["number"], blocker["id"]))
        return 201, me

    def blocked_by(srv, m, body, query, headers):
        if not issue(srv, m[1], m[2]):
            return 404, {"message": "Not Found"}
        return 200, page([by_id(srv, b) for r, n, b in srv.dependencies if r == m[1] and n == int(m[2])], query)

    def blocking(srv, m, body, query, headers):
        me = issue(srv, m[1], m[2])
        if not me:
            return 404, {"message": "Not Found"}
        return 200, page([srv.issues[(r, n)] for (r, n, b) in srv.dependencies if b == me["id"]], query)

    def rm_dep(srv, m, body, query, headers):
        dep = (m[1], int(m[2]), int(m[3]))
        if dep not in srv.dependencies:
            return 404, {"message": "Not Found"}
        srv.dependencies.remove(dep)
        return 200, issue(srv, m[1], m[2])

    server.route("GET", ORG + "/issue-types", types)
    server.route("POST", ORG + "/issue-types", new_type)
    server.route("PUT", ORG + r"/issue-types/(\w+)", put_type)
    server.route("POST", REPO + r"/issues/(\d+)/sub_issues", add_sub)
    server.route("GET", REPO + r"/issues/(\d+)/sub_issues", list_sub)
    server.route("DELETE", REPO + r"/issues/(\d+)/sub_issue", rm_sub)
    server.route("POST", REPO + r"/issues/(\d+)/dependencies/blocked_by", add_dep)
    server.route("GET", REPO + r"/issues/(\d+)/dependencies/blocked_by", blocked_by)
    server.route("GET", REPO + r"/issues/(\d+)/dependencies/blocking", blocking)
    server.route("DELETE", REPO + r"/issues/(\d+)/dependencies/blocked_by/(\d+)", rm_dep)
