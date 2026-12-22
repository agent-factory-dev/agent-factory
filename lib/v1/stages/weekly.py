"""Weekly stage: works no item. Each tick it adds to the event log what the metrics need (lib/v1/telemetry.py), and once a week
it puts the results on the page RESULTS.md of the config's `results_repo`, through a PR.

GitHub holds the state: the week's branch and PR have the week's date in their name, so a restarted loop opens nothing twice. No
session wrote the PR, so no checker reads it. Code merges it when a ticket's PR could be merged too: level 1 and green checks.
"""

import logging

from lib.v1 import config, telemetry
from lib.v1.contracts import STATE, about_item, key, level, parse_ref, read_claim, when
from lib.v1.gh import files, issues, pulls
from lib.v1.gh.core import GHError

log = logging.getLogger("factory.weekly")

PAGE = "RESULTS.md"
BRANCH = "factory/results-"
HEADING = "## Week to "
INTRO = "# Results\n\nWhat the factory did each week, newest first. Written by code from the factory's event log.\n"
EXISTS = 422  # lint: ok the HTTP status for a branch that is already there
GONE = (404, 410)  # lint: ok the HTTP statuses for a deleted issue or PR

_settled = set()  # (repo, week) whose PR is closed: saves asking GitHub every tick; a restart asks once more


def on_tick(ctx):
    events = telemetry.read()
    complete = note_facts(ctx, events)
    note_stuck(ctx, events)
    if complete:  # a page without a ticket's PR would stay without it
        publish(ctx, telemetry.read())


def note_facts(ctx, events):
    """Write down each ticket's job type, and the PR of each done one. False when GitHub could not say: next tick tries again."""
    complete = True
    for item in telemetry.replay(events).values():
        wanted = [(telemetry.JOB_TYPE, _job_type, telemetry.UNKNOWN)] if item.ask_type else []
        if item.claimed and item.state == STATE.DONE and item.pr is None:
            wanted.append((telemetry.PR, _merged_pr, ""))
        for what, ask, nothing in wanted:
            try:
                fact = ask(ctx, item.name)
            except GHError as e:
                if e.status not in GONE:
                    log.warning("%s: %s not written down yet: %s", item.name, what, e)
                    complete = False
                    continue
                fact = nothing
            ctx.event(item.name, what, fact)
    return complete


def _job_type(ctx, item):
    kind = (issues.get(ctx.core, *ctx.issue(item)).get("type") or {}).get("name")
    return next((name for name, j in ctx.onto.jobtypes.items() if j["github-type"] == kind), telemetry.UNKNOWN)


def _merged_pr(ctx, item):
    claim = read_claim(ctx, item)[1]
    if not claim or not claim["pr"]:
        return ""
    return f"{claim['pr']} {pulls.get(ctx.core, *parse_ref(claim['pr']))['title']}"


def note_stuck(ctx, events):
    """One event for each stay in a working state that is longer than `stuck_seconds`. Moving the item is stages/timeouts.py's job."""
    limit = ctx.cfg["stuck_seconds"]
    if limit is None:
        return
    known = telemetry.replay(events)
    for card in ctx.board():
        if card.status not in telemetry.WORKING or card.human_moved:
            continue
        item, seconds = known.get(key(card.name)), (ctx.now() - ctx.entered(card.name, card.status)).total_seconds()
        if seconds >= limit and not (item and item.stuck):
            ctx.event(card.name, telemetry.STUCK, f"{telemetry.span(seconds)} in {card.status}")


def publish(ctx, events):
    """The last full week's section on the page: open its PR, then merge it when it may be merged."""
    repo, (start, end) = ctx.cfg["results_repo"], telemetry.week(ctx.cfg, ctx.now())
    week = f"{end:%Y-%m-%d}"
    if not repo or (repo, week) in _settled:
        return
    if not any(about_item(e) and start <= when(e["ts"]) < end for e in events):
        return  # the factory did nothing that week
    ours = [
        p
        for p in ctx.core.rest("GET", f"/repos/{repo}/pulls?state=all&per_page=100")  # newest first
        if p["head"]["ref"].startswith(BRANCH)
        and ((p["head"]["repo"] or {}).get("full_name") or "").lower() == repo.lower()  # not a fork's
    ]
    pr = next((p for p in ours if p["head"]["ref"] == BRANCH + week), None)
    if pr and pr["state"] == "closed":
        _settled.add((repo, week))  # merged, or a person said no
    elif pr:
        _merge(ctx, repo, pr)
    elif any(p["state"] == "open" for p in ours):
        log.warning("%s: last week's results PR is still open, so this week's waits", repo)  # both would add lines at one place
    else:
        _open(ctx, repo, week, telemetry.markdown(telemetry.results(events, start, end), only_repo=repo))


def _open(ctx, repo, week, text):
    default, head, found = files.read(ctx.core, repo, [PAGE])
    page, branch, title = found[PAGE] or INTRO, BRANCH + week, f"Results of the week to {week}"
    if HEADING + week in page:
        _settled.add((repo, week))
        return
    try:
        ctx.core.rest("POST", f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": head})
    except GHError as e:
        if e.status != EXISTS:
            raise
        head = ctx.core.rest("GET", f"/repos/{repo}/git/ref/heads/{branch}")["object"]["sha"]  # a kill cut the last try short
    files.commit(ctx.core, repo, branch, head, {PAGE: add_week(page, week, text)}, title)
    body = f"Adds the factory's results of the week to {week} to `{PAGE}`. Written by code from the factory's event log."
    pulls.open_pr(ctx.core, repo, branch, default, title, body)


def add_week(page, week, text):
    """The page with the week's section above the older ones."""
    top, mark, older = page.partition(f"\n{HEADING}")
    return f"{top.rstrip()}\n\n{HEADING}{week}\n\n{text}" + (f"{mark}{older}" if mark else "")


def _merge(ctx, repo, pr):
    if level(ctx, repo) != 1 or config.is_protected(PAGE, ctx.cfg):
        return  # a person merges it
    sha = pr["head"]["sha"]
    if pulls.checks_state(pulls.checks(ctx.core, repo, sha)) != "success":
        return
    changed = [f["filename"] for f in ctx.core.rest("GET", f"/repos/{repo}/pulls/{pr['number']}/files")]
    if changed != [PAGE]:
        log.warning("%s#%s changes more than %s, so a person must merge it", repo, pr["number"], PAGE)
        return
    pulls.squash_merge(ctx.core, repo, pr["number"], sha=sha)
