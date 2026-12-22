"""Org issue types, sub-issues and blocked-by dependencies (REST). Sub-issue and dependency calls take an issue's database `id`, not its number."""

MAX_ISSUE_TYPES = 25  # GitHub's limit per org  # lint: ok
PER_PAGE = 100  # lint: ok


def paged(core, path, **query):
    """Every row of a REST list: follows pages of PER_PAGE until one comes back short. `query`: more URL parameters."""
    more = "".join(f"&{k}={v}" for k, v in query.items())
    out, page = [], 1
    while True:
        rows = core.rest("GET", f"{path}?per_page={PER_PAGE}&page={page}{more}")
        out += rows
        if len(rows) < PER_PAGE:
            return out
        page += 1


def list_types(core, org):
    return paged(core, f"/orgs/{org}/issue-types")


def ensure_type(core, org, name, description="", color="gray"):
    """The org issue type with this name, created when missing (idempotent). Raises GHError 422 past 25 types."""
    have = next((t for t in list_types(core, org) if t["name"] == name), None)
    return have or core.rest(
        "POST", f"/orgs/{org}/issue-types", {"name": name, "description": description, "color": color, "is_enabled": True}
    )


def update_type(core, org, issue_type, description):
    """Enable an org issue type and set its description; its name and colour stay."""
    body = {"name": issue_type["name"], "description": description, "color": issue_type["color"], "is_enabled": True}
    return core.rest("PUT", f"/orgs/{org}/issue-types/{issue_type['id']}", body)


def add_sub_issue(core, repo, parent_number, child_id):
    return core.rest("POST", f"/repos/{repo}/issues/{parent_number}/sub_issues", {"sub_issue_id": child_id})


def sub_issues(core, repo, parent_number):
    return paged(core, f"/repos/{repo}/issues/{parent_number}/sub_issues")


def remove_sub_issue(core, repo, parent_number, child_id):
    return core.rest("DELETE", f"/repos/{repo}/issues/{parent_number}/sub_issue", {"sub_issue_id": child_id})


def add_blocked_by(core, repo, number, blocker_id):
    """Mark issue `number` as blocked by the issue whose database id is `blocker_id`."""
    return core.rest("POST", f"/repos/{repo}/issues/{number}/dependencies/blocked_by", {"issue_id": blocker_id})


def blocked_by(core, repo, number):
    return paged(core, f"/repos/{repo}/issues/{number}/dependencies/blocked_by")


def blocking(core, repo, number):
    return paged(core, f"/repos/{repo}/issues/{number}/dependencies/blocking")


def remove_blocked_by(core, repo, number, blocker_id):
    return core.rest("DELETE", f"/repos/{repo}/issues/{number}/dependencies/blocked_by/{blocker_id}")
