"""Fake repo files for FakeServer: reads by path and one-commit writes (GraphQL, in memory)."""

import base64


def install(server):
    server.repos = {"lab/factory-site": {}}  # repo -> {path: text}
    server.commits = []  # (repo, message, [paths]), in order; the head commit is their count

    def head(srv):
        return f"oid{len(srv.commits)}"

    def read(srv, v):
        repo = f"{v['owner']}/{v['name']}"
        if repo not in srv.repos:
            raise LookupError(f"Could not resolve to a Repository with the name '{repo}'.")
        out = {"defaultBranchRef": {"name": "main", "target": {"oid": head(srv)}}}
        for key, expr in v.items():
            if key[0] == "e":
                text = srv.repos[repo].get(expr.removeprefix("HEAD:"))
                out["f" + key[1:]] = None if text is None else {"text": text}
        return {"repository": out}

    def commit(srv, v):
        inp = v["input"]
        repo = inp["branch"]["repositoryNameWithOwner"]
        if inp["expectedHeadOid"] != head(srv) or inp["branch"]["branchName"] != "main":
            raise LookupError("Expected branch to point to another commit")
        added = {a["path"]: base64.b64decode(a["contents"]).decode() for a in inp["fileChanges"]["additions"]}
        srv.repos[repo].update(added)
        srv.commits.append((repo, inp["message"]["headline"], list(added)))
        return {"createCommitOnBranch": {"commit": {"oid": head(srv), "url": "https://github.com/x"}}}

    server.graphql_handlers += [("RepoFiles", read), ("CommitFiles", commit)]
