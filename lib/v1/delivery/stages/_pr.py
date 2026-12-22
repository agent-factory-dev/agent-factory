"""What the ci and merge stages both ask about an item's PR. Not a stage itself (the name starts with `_`)."""

from lib.v1.control import config, contracts
from lib.v1.delivery import readiness
from lib.v1.github import changes, pulls


def of(ctx, item):
    """("org/repo", the PR as GitHub has it now) of the item's claim."""
    claim = contracts.read_claim(ctx, item)[1]
    if not claim or not claim["pr"]:
        raise contracts.ContractError(f"{item} has no PR in its claim")
    repo, number = contracts.parse_ref(claim["pr"])
    return repo, pulls.get(ctx.core, repo, number)


def required(ctx, repo, pr):
    """The names of the checks its base branch requires now."""
    return readiness._required_checks(ctx.core, repo, pr["base"]["ref"])


def ci(ctx, repo, pr, names):
    """(pending, failure or success; the reasons of a failure) for the PR's last commit. `names`: the required checks, and only they
    count. It waits for the running ones, so the builder gets every failure at once; one that failed counts even when another never
    reports. When none is required every check counts, and having none at all is a success: there is nothing to wait for, and
    `human_only` keeps code from merging it."""
    sha = pr["head"]["sha"]
    runs = [r for r in pulls.checks(ctx.core, repo, sha) if not names or r["name"] in names]
    state = pulls.checks_state(runs) if runs or names else "success"
    if state == "success" and set(names) - {r["name"] for r in runs}:
        state = "pending"
    bad = [r for r in runs if pulls.checks_state([r]) == "failure"] if state == "failure" else []
    return state, [f"The check `{r['name']}` ended in {r['conclusion']} on commit {sha[:7]}." for r in bad]


def human_only(ctx, repo, pr, names):
    """Why code may not merge this PR, or None when it may."""
    base = pr["base"]["ref"]
    if contracts.level(ctx, repo) != 1:
        return f"{repo} is at readiness level 0"
    if not names:
        return f"{base} of {repo} requires no check any more"
    paths = changes.files(ctx.core, repo, pr["number"])
    if paths is None:
        return "the PR changes more files than GitHub lists"
    guarded = [p for p in paths if config.is_protected(p, ctx.cfg)]
    return f"the PR changes a protected path: {guarded[0]}" if guarded else None


def conflict(pr):
    """The send-back reason of a branch that does not fit on its base."""
    base = pr["base"]["ref"]
    return f"The branch conflicts with {base}: bring it up to date with {base} and resolve the conflict."


def merge_message(ctx, item, pr):
    """(title, message) of the squash commit. GitHub's own message holds the builder's commit messages; there, as in a title, a
    "fixes #3" would close issue 3, so the message is ours and the title keeps the word and the number apart."""
    repo, number = ctx.issue(item)
    title = contracts._CLOSING.sub(r"\1 issue\2", pr["title"])
    return f"{title} (#{pr['number']})", f"Closes {repo}#{number}"


def block_closed(ctx, item, pr):
    contracts.block(
        ctx,
        item,
        contracts.REASON.NEEDS_DECISION,
        f"its pull request {pr['html_url']} was closed without a merge. To go on, reopen it",
    )
