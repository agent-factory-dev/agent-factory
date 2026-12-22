"""Pull requests and checks. Every function takes a `Core` first and a repo as "owner/name"."""

from urllib.parse import quote

PAGE = 100  # GitHub's largest page for check runs (an API limit, not a setting)  # lint: ok

DIFF = "application/vnd.github.diff"

UPDATE_BRANCH = """mutation($id: ID!) {
  updatePullRequestBranch(input: {pullRequestId: $id, updateMethod: REBASE}) { pullRequest { id } }
}"""
PR_ID = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) { id } }
}"""


def open_pr(core, repo, head, base, title, body):
    return core.rest("POST", f"/repos/{repo}/pulls", {"head": head, "base": base, "title": title, "body": body})


def find_open(core, repo, branch):
    """The open PR from this repo's own `branch`, or None."""
    found = core.rest("GET", f"/repos/{repo}/pulls?state=open&head={repo.split('/')[0]}:{quote(branch, safe='')}")
    return found[0] if found else None


def get(core, repo, number):
    return core.rest("GET", f"/repos/{repo}/pulls/{number}")


def edit_body(core, repo, number, body):
    return core.rest("PATCH", f"/repos/{repo}/pulls/{number}", {"body": body})


def diff(core, repo, number):
    """The PR's unified diff as text."""
    return core.rest("GET", f"/repos/{repo}/pulls/{number}", accept=DIFF)


def checks(core, repo, ref):
    """The check runs on `ref` (a commit sha or branch) as [{name, status, conclusion}]."""
    out, page = [], 1
    while True:
        data = core.rest("GET", f"/repos/{repo}/commits/{ref}/check-runs?per_page={PAGE}&page={page}")
        out += [{"name": c["name"], "status": c["status"], "conclusion": c.get("conclusion")} for c in data["check_runs"]]
        if len(out) >= data["total_count"] or not data["check_runs"]:
            return out
        page += 1


def checks_state(runs):
    """pending (none yet, or one still running), failure (any ended badly) or success (all ended well or were skipped)."""
    if not runs or any(r["status"] != "completed" for r in runs):
        return "pending"
    return "success" if all(r["conclusion"] in ("success", "neutral", "skipped") for r in runs) else "failure"


def squash_merge(core, repo, number, title=None, message=None, sha=None):
    """Squash-merge. `sha` makes GitHub refuse if the head moved since the checks were read."""
    payload = {"merge_method": "squash"}
    for key, val in (("commit_title", title), ("commit_message", message), ("sha", sha)):
        if val:
            payload[key] = val
    return core.rest("PUT", f"/repos/{repo}/pulls/{number}/merge", payload)


def rebase_update(core, repo, number):
    """Rebase the PR's branch onto its base (GraphQL; the REST update-branch call can only merge)."""
    owner, name = repo.split("/")
    pr = core.graphql(PR_ID, {"owner": owner, "name": name, "number": number})["repository"]["pullRequest"]
    return core.graphql(UPDATE_BRANCH, {"id": pr["id"]})
