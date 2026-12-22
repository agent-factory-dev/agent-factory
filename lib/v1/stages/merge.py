"""Merge stage. Merging: code rebases the PR when it is behind its base, squash-merges it and closes the ticket. Your merge: a human
merges the PR, code only closes the ticket.

A rebase makes a new commit, so its checks run again: the item stays in Merging, and the merge happens at the tick that finds the branch
up to date and its last commit green. What decides who merges is asked again right before the merge, since the PR or the config may
have changed after CI: a PR that is a human's by now goes to Blocked (needs-decision), the way out of Merging the ontology has."""

from lib.v1.contracts import REASON, STATE, block, end, send_back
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
    names = _pr.required(ctx, repo, pr)
    if why := _pr.human_only(ctx, repo, pr, names):
        block(ctx, item, REASON.NEEDS_DECISION, f"code may not merge {pr['html_url']}: {why}")
        return
    if changes.behind(ctx.core, repo, pr["base"]["ref"], pr["head"]["sha"]):
        _rebase(ctx, item, repo, pr)
        return
    state, reasons = _pr.ci(ctx, repo, pr, names)
    if state == "failure":
        send_back(ctx, item, "ci", reasons)  # lint: ok who sent it back, not the timer
    elif state == "success":
        # the message is given because GitHub's own holds the builder's commit messages, and a "fixes #3" in one would close issue 3
        ticket_repo, number = ctx.issue(item)
        title, message = f"{pr['title']} (#{pr['number']})", f"Closes {ticket_repo}#{number}"
        pulls.squash_merge(ctx.core, repo, pr["number"], title, message, sha=pr["head"]["sha"])
        _done(ctx, item, pr, "squash-merged")


def _rebase(ctx, item, repo, pr):
    try:
        pulls.rebase_update(ctx.core, repo, pr["number"])
    except GHError as e:
        if "conflict" not in e.message.lower() and pr.get("mergeable") is not False:
            raise
        send_back(ctx, item, "merge", [_pr.conflict(pr)])


def _done(ctx, item, pr, how):
    issues.close(ctx.core, *ctx.issue(item), "completed")
    end(ctx, item, "done", STATE.DONE, f"{how} {pr['html_url']}")
