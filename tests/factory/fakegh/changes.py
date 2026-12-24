"""Fake routes for what the ci and merge stages ask about a PR: its files, how far it is behind, the required checks, a rebase.

`install(server, repo)` for one target repo; a test then changes `server.pr`:
  required (check names), files ([{filename, previous_filename}]: the PR's list, which GitHub gives for what the branch holds when
  asked; a commit not in `holds` changes the same), behind (commits), rebase_error (a GraphQL message),
  holds ({sha: (commit messages, fork, files)}, read with `holds_of`): each commit of a PR's branch, with the commit of main it
  left from and its files ({path: (mode, bytes)}). trees ({sha: files}): the
  commits of main. A rebase puts a commit on `main` (a sha in `trees`); it changes a file both changed with `merge`."""

import base64
import hashlib
from types import SimpleNamespace

from github import changes as product

MAIN = {"src/a.py": ("100644", b"".join(b"line %d\n" % n for n in range(1, 21)))}


def blob_id(data):
    return hashlib.sha1(b"blob %d\0%s" % (len(data), data)).hexdigest()


def install(server, repo, required=("ci",)):
    pr = server.pr = SimpleNamespace(
        required=list(required), files=[{"filename": "src/a.py"}], behind=0, rebase_error=None, holds={}, trees={"m0": MAIN}, main="m0"
    )

    def holds_of(sha):
        if sha not in pr.holds:
            own = dict(MAIN)
            for f in pr.files:
                mode, data = MAIN.get(f["filename"], ("100644", b"line 18\n"))
                own[f["filename"]] = (mode, data.replace(b"line 18\n", f"line 18 of {sha}\n".encode()))
                if old := f.get("previous_filename"):
                    pr.trees["m0"] = pr.trees["m0"] | {old: ("100644", b"old\n")}
            pr.holds[sha] = (["Add line numbers"], "m0", own)
        return pr.holds[sha]

    pr.holds_of = holds_of

    def compare(srv, m, body, query, headers):
        messages, fork, _ = holds_of(m[1])
        author = {"name": "Agent Factory", "email": "factory@localhost", "date": "2026-12-21T12:00:00Z"}
        parents = [2 if x.startswith("Merge ") else 1 for x in messages]
        commits = [{"commit": {"message": x, "author": author}, "parents": [{}] * n} for x, n in zip(messages, parents, strict=True)]
        got = {"behind_by": pr.behind, "total_commits": len(commits), "commits": commits, "merge_base_commit": {"sha": fork}}
        return 200, got

    def tree(srv, m, body, query, headers):
        held = pr.trees[m[1]] if m[1] in pr.trees else holds_of(m[1])[2]
        rows = [{"path": path, "mode": mode, "type": "blob", "sha": blob_id(data)} for path, (mode, data) in held.items()]
        return 200, {"truncated": False, "tree": [{"path": "src", "mode": "040000", "type": "tree", "sha": "t"}, *rows]}

    def blob(srv, m, body, query, headers):
        every = [*pr.trees.values(), *(held for _, _, held in pr.holds.values())]
        data = next(data for held in every for _, data in held.values() if blob_id(data) == m[1])
        return 200, {"content": base64.encodebytes(data).decode(), "encoding": "base64"}

    def rebased(sha):
        """What `sha` holds once it is rebased onto main: its change on main's files."""
        messages, fork, held = holds_of(sha)
        was, now = pr.trees[fork], pr.trees[pr.main]
        out = dict(now)
        for path, file in held.items():
            if file != was.get(path):
                both = path in now and now[path] != was.get(path)
                out[path] = (file[0], product._merge(now[path][1], was[path][1], file[1])) if both else file
        return [x for x in messages if not x.startswith("Merge ")], pr.main, out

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
        pr.holds[new] = rebased(old)
        found["head"] = {**found["head"], "sha": new}  # a new commit: no checks yet
        pr.behind = 0
        return {"updatePullRequestBranch": {"pullRequest": {"id": v["id"]}}}

    server.route("GET", f"/repos/{repo}/pulls/(\\d+)/files", files)
    server.route("GET", f"/repos/{repo}/compare/(?:main|m\\d+)\\.\\.\\.([\\w.-]+)", compare)
    server.route("GET", f"/repos/{repo}/git/commits/([\\w.-]+)", lambda *_: (200, {"parents": [{"sha": pr.main}]}))
    server.route("GET", f"/repos/{repo}/rules/branches/main", rules)
    server.route("GET", f"/repos/{repo}/git/trees/([\\w.-]+)", tree)
    server.route("GET", f"/repos/{repo}/git/blobs/(\\w+)", blob)
    server.route("GET", f"/repos/{repo}/branches/main", lambda *_: (200, {"protection": {}}))
    server.graphql_handlers.insert(0, ("updatePullRequestBranch", rebase))  # before the one of pulls.py, which changes no commit
