"""Org issue types, sub-issues and blocked-by dependencies (REST). Sub-issue and dependency calls take an issue's database `id`, not its number."""

MAX_ISSUE_TYPES = 25  # GitHub's limit per org


def list_types(core, org):
    return core.rest("GET", f"/orgs/{org}/issue-types")


def ensure_type(core, org, name, description="", color="gray"):
    """The org issue type with this name, created when missing (idempotent). Raises GHError 422 past 25 types."""
    have = next((t for t in list_types(core, org) if t["name"] == name), None)
    return have or core.rest(
        "POST", f"/orgs/{org}/issue-types", {"name": name, "description": description, "color": color, "is_enabled": True}
    )


def add_sub_issue(core, repo, parent_number, child_id):
    return core.rest("POST", f"/repos/{repo}/issues/{parent_number}/sub_issues", {"sub_issue_id": child_id})


def sub_issues(core, repo, parent_number):
    return core.rest("GET", f"/repos/{repo}/issues/{parent_number}/sub_issues")


def remove_sub_issue(core, repo, parent_number, child_id):
    return core.rest("DELETE", f"/repos/{repo}/issues/{parent_number}/sub_issue", {"sub_issue_id": child_id})


def add_blocked_by(core, repo, number, blocker_id):
    """Mark issue `number` as blocked by the issue whose database id is `blocker_id`."""
    return core.rest("POST", f"/repos/{repo}/issues/{number}/dependencies/blocked_by", {"issue_id": blocker_id})


def blocked_by(core, repo, number):
    return core.rest("GET", f"/repos/{repo}/issues/{number}/dependencies/blocked_by")


def blocking(core, repo, number):
    return core.rest("GET", f"/repos/{repo}/issues/{number}/dependencies/blocking")


def remove_blocked_by(core, repo, number, blocker_id):
    return core.rest("DELETE", f"/repos/{repo}/issues/{number}/dependencies/blocked_by/{blocker_id}")
