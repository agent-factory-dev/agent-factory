"""Fake pull request, diff, check-run, merge and rebase-update routes for FakeServer (in memory)."""

from urllib.parse import unquote

REPO = r"/repos/([\w.-]+/[\w.-]+)"


def install(server):
    server.pulls = {}  # (repo, number) -> pr dict
    server.diffs = {}  # (repo, number) -> diff text
    server.check_runs = {}  # (repo, ref) -> [check run dicts]
    server.rebased = []  # PR node ids that were rebase-updated
    server.merged = []  # (repo, number, merge_method)

    def open_pr(srv, m, body, query, headers):
        repo = m[1]
        number = 1 + sum(1 for r, _ in srv.pulls if r == repo)
        pr = {
            "number": number,
            "id": 5000 + number,
            "node_id": f"PR_{repo}_{number}",
            "title": body["title"],
            "body": body["body"],
            "state": "open",
            "merged": False,
            "head": {"ref": body["head"], "sha": f"sha{number}-{repo.replace('/', '_')}"},
            "base": {"ref": body["base"]},
            "html_url": f"https://github.com/{repo}/pull/{number}",
        }
        srv.pulls[(repo, number)] = pr
        srv.diffs[(repo, number)] = f"diff --git a/{body['head']} b/{body['head']}\n+change for {body['title']}\n"
        return 201, pr

    def find(srv, m, body, query, headers):
        q = dict(x.split("=") for x in query.split("&"))
        branch = unquote(q["head"]).partition(":")[2]
        return 200, [p for (r, _), p in srv.pulls.items() if (r, p["head"]["ref"], p["state"]) == (m[1], branch, q["state"])]

    def get(srv, m, body, query, headers):
        key = (m[1], int(m[2]))
        if key not in srv.pulls:
            return 404, {"message": "Not Found"}
        if "diff" in headers["Accept"]:
            return 200, srv.diffs[key].encode()
        return 200, srv.pulls[key]

    def checks(srv, m, body, query, headers):
        runs, q = srv.check_runs.get((m[1], m[2]), []), dict(x.split("=") for x in query.split("&") if x)
        size, page = int(q.get("per_page", 30)), int(q.get("page", 1))
        return 200, {"total_count": len(runs), "check_runs": runs[(page - 1) * size : page * size]}

    def edit(srv, m, body, query, headers):
        pr = srv.pulls.get((m[1], int(m[2])))
        if not pr:
            return 404, {"message": "Not Found"}
        pr |= body
        return 200, pr

    def merge(srv, m, body, query, headers):
        pr = srv.pulls.get((m[1], int(m[2])))
        if not pr:
            return 404, {"message": "Not Found"}
        if body.get("sha") and body["sha"] != pr["head"]["sha"]:
            return 409, {"message": "Head branch was modified. Review and try the merge again."}
        pr.update(state="closed", merged=True)
        srv.merged.append((m[1], pr["number"], body["merge_method"]))
        return 200, {"merged": True, "sha": f"merge-{pr['number']}", "message": "Pull Request successfully merged"}

    def pr_id(srv, v):
        pr = srv.pulls.get((f"{v['owner']}/{v['name']}", v["number"]))
        if not pr:
            raise LookupError("Could not resolve to a PullRequest")
        return {"repository": {"pullRequest": {"id": pr["node_id"]}}}

    def rebase(srv, v):
        srv.rebased.append(v["id"])
        return {"updatePullRequestBranch": {"pullRequest": {"id": v["id"]}}}

    server.route("POST", REPO + "/pulls", open_pr)
    server.route("GET", REPO + "/pulls", find)
    server.route("GET", REPO + r"/pulls/(\d+)", get)
    server.route("GET", REPO + r"/commits/([\w.-]+)/check-runs", checks)
    server.route("PATCH", REPO + r"/pulls/(\d+)", edit)
    server.route("PUT", REPO + r"/pulls/(\d+)/merge", merge)
    server.graphql_handlers += [("pullRequest(number", pr_id), ("updatePullRequestBranch", rebase)]
