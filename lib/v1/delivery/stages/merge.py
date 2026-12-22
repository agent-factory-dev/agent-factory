"""Merge stage. Merging: code rebases the PR when it is behind its base, squash-merges it and closes the ticket. Your merge: a human
merges the PR, code only closes the ticket. Each tick: a split parent, which is never built, closes when its children are done.

A rebase makes a new commit, so its checks run again: the item stays in Merging, and the merge happens at the tick that finds the branch
up to date and its last commit green. What decides who merges is asked again right before the merge, since the PR, the config or the
required checks may have changed after CI: a PR that is a human's by now goes to Your merge."""

from http import HTTPStatus

from lib.v1.control import ontology
from lib.v1.control.contracts import STATE, end, key, notes, send_back
from lib.v1.control.status import STATUS
from lib.v1.delivery import gate
from lib.v1.delivery.stages import _pr
from lib.v1.github import changes, issues, pulls
from lib.v1.github.core import GHError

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


# ---- split parents ----


def on_tick(ctx):
    """A split parent closes as Done when every child is. A child closed any other way, or deleted, leaves it in Ready, for the owner."""
    failed = []
    for card in list(ctx.board()):
        if card.status != STATE.READY or card.human_moved:
            continue
        try:
            split = notes(ctx, card.name, "split")
            if split and all(_is_done(ctx, card.name, n) for n in split[-1][1]["children"]):
                issues.close(ctx.core, *ctx.issue(card.name), "completed")
                ctx.move(card.name, STATE.DONE, "all its children are done")
        except Exception as e:  # noqa: BLE001 one bad card must not stop the others
            failed.append(e)
    if failed:
        raise ExceptionGroup("split parents", failed)


def _is_done(ctx, parent, number):
    """Status Done, which only a merge gives. The issue being closed is not enough: a person may close it with the work not done."""
    child = ontology.full_name(key(parent)[0], "ticket", number)
    try:
        issues.get(ctx.core, *ctx.issue(child))
        return ctx.fields(child).get(STATUS) == STATE.DONE
    except GHError as e:
        if e.status in gate.GONE:
            return False
        raise
