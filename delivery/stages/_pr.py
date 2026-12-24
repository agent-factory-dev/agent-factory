"""What the ci and merge stages both ask about an item's PR. Not a stage itself (the name starts with `_`)."""

from http import HTTPStatus
from itertools import takewhile

from control import config, contracts
from delivery import readiness
from github import changes, issues, pulls
from github.core import GHError

# In the claim's counts: how often the item went back to Checking from here. check.py names the next session's folder with it.
CHECKED_AGAIN = "checked-again"
NO_RECORD = "There is no record of which commit passed the check"
# GitHub's answers for a commit it cannot compare: gone, or a diff over its size limit
NO_COMPARE = (HTTPStatus.NOT_FOUND, HTTPStatus.NOT_ACCEPTABLE, HTTPStatus.UNPROCESSABLE_ENTITY)


def of(ctx, item):
    """("org/repo", the PR as GitHub has it now) of the item's claim."""
    claim = contracts.read_claim(ctx, item)[1]
    if not claim or not claim["pr"]:
        raise contracts.ContractError(f"{item} has no PR in its claim")
    repo, number = contracts.parse_ref(claim["pr"])
    return repo, pulls.get(ctx.core, repo, number)


def required(ctx, repo, pr):
    """The names of the checks its base branch requires now."""
    return readiness._required_checks(ctx.core, repo, pr["base"]["ref"]) or []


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


def unchecked(ctx, item, repo, pr, merges=False):
    """Why no checker has passed what the PR's branch holds now, or None. The last verdict counts: a PASS of this very commit,
    or of one that differs from it only in the base under it, as after the factory's own rebase. `merges`: see `same_change`."""
    found = contracts.notes(ctx, item, "checker-verdict")
    last = found[-1][1] if found else {}
    passed, head = last.get("commit") if last.get("verdict") == "PASS" else None, pr["head"]["sha"]
    if not passed:
        return NO_RECORD
    if passed == head:
        return None
    try:
        # once merged, the base branch holds the change itself, so the comparison is with where it was before
        base = changes.parent(ctx.core, repo, pr["merge_commit_sha"]) if pr["merged"] else pr["base"]["ref"]
        if changes.same_change(ctx.core, repo, base, passed, head, merges):
            return None
    except GHError as e:
        if e.status not in NO_COMPARE:
            raise  # the next tick asks again
    return f"The pull request holds commit {head[:10]}, and what passed the check is commit {passed[:10]}"


def check_again(ctx, item, pr, why):
    """Back to Checking, with the reason on the ticket. The old session is let go, and the count gives the next one a folder of its
    own. Rounds stay: nothing was found to fix."""
    mark = f'<!-- factory:check-again {{"commit": "{pr["head"]["sha"]}"}} -->'
    said = reversed(contracts.own_comments(ctx, item))
    since = takewhile(lambda c: not c["body"].startswith("<!-- factory:checker-verdict "), said)
    if not any(c["body"].startswith(mark) for c in since):  # once until the next verdict, also when a kill brings us here again
        text = f"**The work is checked again before it can be merged.** {why}. {contracts.NOTHING}"
        issues.comment(ctx.core, *ctx.issue(item), f"{mark}\n{text}")
    counts = contracts.read_claim(ctx, item)[1]["counts"]
    contracts.update_claim(ctx, item, session=None, counts={**counts, CHECKED_AGAIN: counts.get(CHECKED_AGAIN, 0) + 1})
    ctx.move(item, contracts.STATE.CHECKING, why)


def human_only(ctx, repo, pr, names):
    """Why code may not merge this PR, or None when it may."""
    base = pr["base"]["ref"]
    if contracts.level(ctx, repo) != 1:
        return f"{repo} is at readiness level 0"
    if not names:
        return f"{base} of {repo} requires no check any more"
    paths = changes.files(ctx.core, repo, base, pr["head"]["sha"])  # of the commit that is merged
    if paths is None:
        return "the change, or the repository, has too many files for code to check"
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
