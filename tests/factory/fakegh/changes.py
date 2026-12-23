"""Fake routes for what the ci and merge stages ask about a PR: its files, how far it is behind, the required checks, a rebase.

`install(server, repo)` for one target repo; a test then changes `server.pr`:
  required (check names), files ([{filename, previous_filename}]), behind (commits), rebase_error (a GraphQL message),
  holds ({sha: (commit messages, diff)}, read with `holds_of`): what each commit of a PR's branch adds to main. A sha that is
  not in it holds something of its own."""

from types import SimpleNamespace


def install(server, repo, required=("ci",)):
    pr = server.pr = SimpleNamespace(required=list(required), files=[{"filename": "src/a.py"}], behind=0, rebase_error=None, holds={})

    def holds_of(sha):
        diff = (
            f"diff --git a/src/a.py b/src/a.py\nindex 1111111..2222222 100644\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1,2 @@\n a\n+{sha}\n"
        )
        return pr.holds.setdefault(sha, (["Add line numbers"], diff))

    pr.holds_of = holds_of

    def compare(srv, m, body, query, headers):
        messages, diff = holds_of(m[1])
        if "diff" in headers["Accept"]:
            return 200, diff.encode()
        author = {"name": "Agent Factory", "email": "factory@localhost", "date": "2026-12-21T12:00:00Z"}
        parents = [2 if x.startswith("Merge ") else 1 for x in messages]
        commits = [{"commit": {"message": x, "author": author}, "parents": [{}] * n} for x, n in zip(messages, parents, strict=True)]
        return 200, {"behind_by": pr.behind, "total_commits": len(commits), "commits": commits}

    def files(srv, m, body, query, headers):
        q = dict(x.split("=") for x in query.split("&"))
        size, page = int(q["per_page"]), int(q["page"])
        return 200, pr.files[(page - 1) * size : page * size]

    def rules(*_):
        checks = [{"context": c} for c in pr.required]
        return 200, [{"type": "required_status_checks", "parameters": {"required_status_checks": checks}}] if checks else []

    def rebase(srv, v):
        if pr.rebase_error:
            raise LookupError(pr.rebase_error)
        srv.rebased.append(v["id"])
        found = next(p for p in srv.pulls.values() if p["node_id"] == v["id"])
        old, new = found["head"]["sha"], f"{found['head']['sha']}-rebased"
        messages, diff = holds_of(old)  # the same change on a base that changed the same file: other line numbers and blob ids
        diff = diff.replace("1111111..2222222", "3333333..4444444").replace("@@ -1 +1,2 @@", "@@ -9 +9,2 @@")
        pr.holds[new] = ([x for x in messages if not x.startswith("Merge ")], diff)
        found["head"] = {**found["head"], "sha": new}  # a new commit: no checks yet
        pr.behind = 0
        return {"updatePullRequestBranch": {"pullRequest": {"id": v["id"]}}}

    server.route("GET", f"/repos/{repo}/pulls/(\\d+)/files", files)
    server.route("GET", f"/repos/{repo}/compare/main\\.\\.\\.([\\w.-]+)", compare)
    server.route("GET", f"/repos/{repo}/rules/branches/main", rules)
    server.route("GET", f"/repos/{repo}/branches/main", lambda *_: (200, {"protection": {}}))
    server.graphql_handlers.insert(0, ("updatePullRequestBranch", rebase))  # before the one of pulls.py, which changes no commit
