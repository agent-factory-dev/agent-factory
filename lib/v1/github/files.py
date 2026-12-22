"""Files on a repo's default branch (GraphQL): read several at once, and write several in one commit."""

import base64

from lib.v1.github.core import GHError


def read(core, repo, paths):
    """(branch, head commit, {path: text}); the text is None for a file that is not there."""
    owner, name = repo.split("/")
    args = "".join(f", $e{i}: String!" for i in range(len(paths)))
    blobs = " ".join(f"f{i}: object(expression: $e{i}) {{ ... on Blob {{ text }} }}" for i in range(len(paths)))
    q = (
        f"query RepoFiles($owner: String!, $name: String!{args}) {{ repository(owner: $owner, name: $name) {{ "
        f"defaultBranchRef {{ name target {{ oid }} }} {blobs} }} }}"
    )
    exprs = {f"e{i}": f"HEAD:{p}" for i, p in enumerate(paths)}
    r = core.graphql(q, {"owner": owner, "name": name, **exprs})["repository"]
    ref = r["defaultBranchRef"]
    if not ref:
        raise GHError(0, "the repo has no commits yet", repo)
    return ref["name"], ref["target"]["oid"], {p: (r[f"f{i}"] or {}).get("text") for i, p in enumerate(paths)}


def commit(core, repo, branch, head, files, message):
    """Write {path: text} as one commit on `branch`. GitHub refuses it when `head` is no longer the branch's last commit."""
    q = "mutation CommitFiles($input: CreateCommitOnBranchInput!) { createCommitOnBranch(input: $input) { commit { oid url } } }"
    additions = [{"path": p, "contents": base64.b64encode(t.encode()).decode()} for p, t in files.items()]
    inp = {
        "branch": {"repositoryNameWithOwner": repo, "branchName": branch},
        "expectedHeadOid": head,
        "message": {"headline": message},
        "fileChanges": {"additions": additions},
    }
    return core.graphql(q, {"input": inp})["createCommitOnBranch"]["commit"]
