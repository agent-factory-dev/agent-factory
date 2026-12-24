"""Fake issue and comment routes for FakeServer (in memory)."""

from datetime import UTC, datetime

from tests.factory import words
from tests.factory.fakegh.hierarchy import page

REPO = r"/repos/([\w.-]+/[\w.-]+)"


def stamp(server):
    return server.now().strftime("%Y-%m-%dT%H:%M:%SZ")


def install(server):
    server.now = lambda: datetime.now(UTC)  # a test with its own clock sets it
    server.issues = {}  # (repo, number) -> issue dict
    server.comments = {}  # id -> comment dict
    server.next_id = 1000

    def new_id():
        server.next_id += 1
        return server.next_id

    def create(srv, m, body, query, headers):
        repo = m[1]
        number = 1 + sum(1 for r, _ in srv.issues if r == repo)
        issue = {
            "number": number,
            "id": new_id(),
            "node_id": None,
            "title": body["title"],
            "body": body.get("body", ""),
            "state": "open",
            "state_reason": None,
            "type": {"name": body["type"]} if body.get("type") else None,
            "assignees": [{"login": a} for a in body.get("assignees", [])],
            "html_url": f"https://github.com/{repo}/issues/{number}",
            "updated_at": stamp(srv),
            "closed_at": None,
            "user": srv.writer(headers)["user"],
            "performed_via_github_app": None,  # GitHub names the App on its comments, not on its issues
        }
        issue["node_id"] = f"I_{issue['id']}"  # what a real issue carries; projects take it as contentId
        srv.issues[(repo, number)] = issue
        return 201, issue

    def find(srv, m):
        return srv.issues.get((m[1], int(m[2])))

    def get(srv, m, body, query, headers):
        issue = find(srv, m)
        return (200, issue) if issue else (404, {"message": "Not Found"})

    def list_issues(srv, m, body, query, headers):
        q = dict(kv.split("=") for kv in query.split("&"))
        rows = [{**i, "issue_field_values": srv.values_of((m[1], i["number"]))} for (repo, _), i in srv.issues.items() if repo == m[1]]
        rows += [{**p, "pull_request": {"url": p["html_url"]}} for (repo, _), p in srv.pulls.items() if repo == m[1]]
        rows = [r for r in rows if q.get("state", "open") in (r["state"], "all")]
        return 200, page(sorted(rows, key=lambda r: r["number"], reverse=q.get("direction") != "asc"), query)

    def edit(srv, m, body, query, headers):
        issue = find(srv, m)
        if not issue:
            return 404, {"message": "Not Found"}
        if body.get("state_reason") not in (None, "completed", "not_planned", "duplicate"):
            return 422, {"message": "Validation Failed"}
        issue.update(body | ({"type": {"name": body["type"]}} if body.get("type") else {}))
        issue["updated_at"] = stamp(srv)
        issue["closed_at"] = (issue["closed_at"] or stamp(srv)) if issue["state"] == "closed" else None
        return 200, issue

    def comment(srv, m, body, query, headers):
        issue = find(srv, m)
        if not issue:
            return 404, {"message": "Not Found"}
        c = {"id": new_id(), "body": body["body"], "issue": issue["number"], "repo": m[1], **srv.writer(headers)}
        srv.comments[c["id"]] = c
        words.heard("ticket", c["body"])
        issue["updated_at"] = stamp(srv)
        return 201, c

    def list_comments(srv, m, body, query, headers):
        if not find(srv, m):
            return 404, {"message": "Not Found"}
        return 200, page([c for c in srv.comments.values() if (c["repo"], c["issue"]) == (m[1], int(m[2]))], query)

    def edit_comment(srv, m, body, query, headers):
        c = srv.comments.get(int(m[2]))
        if not c or c["repo"] != m[1]:
            return 404, {"message": "Not Found"}
        c["body"] = body["body"]
        words.heard("ticket", c["body"])
        return 200, c

    def assign(srv, m, body, query, headers):
        issue = find(srv, m)
        if not issue:
            return 404, {"message": "Not Found"}
        for a in body["assignees"]:
            if a not in [x["login"] for x in issue["assignees"]]:
                issue["assignees"].append({"login": a})
        return 201, issue

    def unassign(srv, m, body, query, headers):
        issue = find(srv, m)
        if not issue:
            return 404, {"message": "Not Found"}
        issue["assignees"] = [a for a in issue["assignees"] if a["login"] not in body["assignees"]]
        return 200, issue

    server.route("DELETE", REPO + r"/issues/(\d+)/assignees", unassign)
    server.route("POST", REPO + "/issues", create)
    server.route("GET", REPO + "/issues", list_issues)
    server.route("GET", REPO + r"/issues/(\d+)", get)
    server.route("PATCH", REPO + r"/issues/(\d+)", edit)
    server.route("POST", REPO + r"/issues/(\d+)/comments", comment)
    server.route("GET", REPO + r"/issues/(\d+)/comments", list_comments)
    server.route("PATCH", REPO + r"/issues/comments/(\d+)", edit_comment)
    server.route("POST", REPO + r"/issues/(\d+)/assignees", assign)
