"""Fake routes for what the ci and merge stages ask about a PR: its files, how far it is behind, the required checks, a rebase.

`install(server, repo)` for one target repo; a test then changes `server.pr`:
  required (check names), files ([{filename, previous_filename}]), behind (commits), rebase_error (a GraphQL message)."""

from types import SimpleNamespace


def install(server, repo, required=("ci",)):
    pr = server.pr = SimpleNamespace(required=list(required), files=[{"filename": "src/a.py"}], behind=0, rebase_error=None)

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
        found["head"] = {**found["head"], "sha": f"{found['head']['sha']}-rebased"}  # a new commit: no checks yet
        pr.behind = 0
        return {"updatePullRequestBranch": {"pullRequest": {"id": v["id"]}}}

    server.route("GET", f"/repos/{repo}/pulls/(\\d+)/files", files)
    server.route("GET", f"/repos/{repo}/compare/main\\.\\.\\.([\\w.-]+)", lambda *_: (200, {"behind_by": pr.behind}))
    server.route("GET", f"/repos/{repo}/rules/branches/main", rules)
    server.route("GET", f"/repos/{repo}/branches/main", lambda *_: (200, {"protection": {}}))
    server.graphql_handlers.insert(0, ("updatePullRequestBranch", rebase))  # before the one of pulls.py, which changes no commit
