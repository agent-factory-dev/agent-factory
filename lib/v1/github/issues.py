"""Issues and comments. Every function takes a `Core` first and a repo as "owner/name". No labels: factory signals live in fields."""

from lib.v1.github.hierarchy import paged

CLOSE_REASONS = ("completed", "not_planned", "duplicate")


def create(core, repo, title, body, issue_type=None, assignees=None):
    """Open an issue (with its issue type, when given). Returns the issue dict (number, id, html_url, ...)."""
    payload = {"title": title, "body": body}
    if issue_type:
        payload["type"] = issue_type
    if assignees:
        payload["assignees"] = list(assignees)
    return core.rest("POST", f"/repos/{repo}/issues", payload)


def get(core, repo, number):
    return core.rest("GET", f"/repos/{repo}/issues/{number}")


def list_all(core, repo):
    """Every issue of the repo, open and closed, oldest first, each with its `issue_field_values` (fields.by_name reads them)."""
    rows = paged(core, f"/repos/{repo}/issues", state="all", sort="created", direction="asc")
    return [r for r in rows if not r.get("pull_request")]  # GitHub lists PRs as issues


def edit_body(core, repo, number, body):
    return core.rest("PATCH", f"/repos/{repo}/issues/{number}", {"body": body})


def body_edited_at(core, repo, number):
    """When the issue's text was last changed, or None when it is as it was filed. (REST has only `updated_at`, which a comment moves too.)"""
    q = "query IssueEdited($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) { issue(number: $number) { lastEditedAt } } }"
    owner, name = repo.split("/")
    return core.graphql(q, {"owner": owner, "name": name, "number": number})["repository"]["issue"]["lastEditedAt"]


def set_type(core, repo, number, issue_type):
    return core.rest("PATCH", f"/repos/{repo}/issues/{number}", {"type": issue_type})


def comment(core, repo, number, body):
    """Add a comment; returns it (its `id` is what edit_comment needs)."""
    return core.rest("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})


def comments(core, repo, number):
    """The issue's comments, oldest first."""
    return paged(core, f"/repos/{repo}/issues/{number}/comments")


def edit_comment(core, repo, comment_id, body):
    return core.rest("PATCH", f"/repos/{repo}/issues/comments/{comment_id}", {"body": body})


def assign(core, repo, number, assignees):
    return core.rest("POST", f"/repos/{repo}/issues/{number}/assignees", {"assignees": list(assignees)})


def unassign(core, repo, number, assignees):
    return core.rest("DELETE", f"/repos/{repo}/issues/{number}/assignees", {"assignees": list(assignees)})


def close(core, repo, number, reason):
    """Close with a native close reason: completed, not_planned or duplicate."""
    if reason not in CLOSE_REASONS:
        raise ValueError(f"close reason must be one of {CLOSE_REASONS}, not {reason!r}")
    return core.rest("PATCH", f"/repos/{repo}/issues/{number}", {"state": "closed", "state_reason": reason})
