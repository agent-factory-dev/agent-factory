"""Merge stage. Merging: code rebases the PR when it is behind its base, squash-merges it and closes the ticket. Your merge: a human
merges the PR, code only closes the ticket.

A rebase makes a new commit, so its checks run again: the item stays in Merging, and the merge happens at the tick that finds the branch
up to date and its last commit green. What decides who merges is asked again right before the merge, since the PR, the config or the
required checks may have changed after CI: a PR that is a human's by now goes to Your merge."""

from http import HTTPStatus

from lib.v1.contracts import STATE, end, send_back
from lib.v1.gh import changes, issues, pulls
from lib.v1.gh.core import GHError
from lib.v1.stages import _pr
from lib.v1.status import STATUS

handles = [STATE.MERGING, STATE.YOUR_MERGE]


def run(ctx, item):
    repo, pr = _pr.of(ctx, item)
    yours = ctx.gh.get_fields(item)[STATUS] == STATE.YOUR_MERGE
    if pr["merged"]:  # by the human, or by code that was killed before it could close the ticket
        _done(ctx, item, pr, "a human merged" if yours else "merged")
    elif yours:
        return
    elif pr["state"] != "open":
        _pr.block_closed(ctx, item, pr)
    else:
        _merge(ctx, item, repo, pr)


def _merge(ctx, item, repo, pr):
    if changes.behind(ctx.core, repo, pr["base"]["ref"], pr["head"]["sha"]):
        _rebase(ctx, item, repo, pr)
        return
    names = _pr.required(ctx, repo, pr)
    state, reasons = _pr.ci(ctx, repo, pr, names)
    if state == "failure":
        send_back(ctx, item, "ci", reasons)  # lint: ok who sent it back, not the timer
    elif state == "pending":
        return
    elif why := _pr.human_only(ctx, repo, pr, names):
        ctx.move(item, STATE.YOUR_MERGE, f"code may not merge it any more; {why}")
    else:
        pulls.squash_merge(ctx.core, repo, pr["number"], *_pr.merge_message(ctx, item, pr), sha=pr["head"]["sha"])
        _done(ctx, item, pr, "squash-merged")


def _rebase(ctx, item, repo, pr):
    try:
        pulls.rebase_update(ctx.core, repo, pr["number"])
    except GHError as e:
        if "conflict" not in e.message.lower() and pr.get("mergeable") is not False:
            raise
        send_back(ctx, item, "merge", [_pr.conflict(pr)])


def _close(ctx, item):
    """The PR's "Closes" line makes GitHub close the ticket too. When both come at the same moment ours is refused (seen live, D49)."""
    try:
        issues.close(ctx.core, *ctx.issue(item), "completed")
    except GHError as e:
        if e.status != HTTPStatus.UNPROCESSABLE_ENTITY or issues.get(ctx.core, *ctx.issue(item))["state"] != "closed":
            raise


def _done(ctx, item, pr, how):
    _close(ctx, item)
    end(ctx, item, "done", STATE.DONE, f"{how} {pr['html_url']}")
