"""CI stage: waits for the checks of the PR, then says who merges it.

  a commit no checker has passed                        Checking, whatever its checks say (`_pr.unchecked`)
  red                                                   Sent back (Rounds + 1)
  green, readiness level 1 and no protected path        Merging
  green otherwise                                       Your merge
  a conflict with the base                              Sent back: GitHub starts no pull_request workflow on such a PR
  the PR was merged by a human already                  Your merge, whose stage closes the ticket
  the PR was closed without a merge                     Blocked (needs-decision)
No result yet: it returns and looks again next tick; the time limit is control/stages/timeouts.py's."""

from control.contracts import STATE, send_back
from delivery.stages import _pr

handles = [STATE.CI]


def run(ctx, item):
    repo, pr = _pr.of(ctx, item)
    if pr["merged"]:
        ctx.move(item, STATE.YOUR_MERGE, "a human merged the PR before CI was done")
        return
    if pr["state"] != "open":
        _pr.block_closed(ctx, item, pr)
        return
    if why := _pr.unchecked(ctx, item, repo, pr):  # before the checks are read: nobody answers for those of an unchecked commit
        _pr.check_again(ctx, item, pr, why)
        return
    names = _pr.required(ctx, repo, pr)
    state, reasons = _pr.ci(ctx, repo, pr, names)
    if state == "failure":
        send_back(ctx, item, "ci", reasons)  # lint: ok who sent it back, not the timer
    elif pr.get("mergeable") is False:  # None: GitHub is still working it out
        send_back(ctx, item, "merge", [_pr.conflict(pr)])
    elif state == "pending":
        return
    elif why := _pr.human_only(ctx, repo, pr, names):
        if pr.get("mergeable", True) is not None:  # nothing looks for a conflict after this: wait until GitHub knows
            ctx.move(item, STATE.YOUR_MERGE, f"no check is red; {why}")
    else:
        ctx.move(item, STATE.MERGING, "CI green, readiness level 1")
