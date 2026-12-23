"""The ci and merge stages against the fake GitHub. Run: `tests/run-all.sh --noclaude v1_merge`."""

import contextlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import contracts, pipeline
from control.contracts import BLOCK_REASON, REASON, ROUNDS, STATE, WORKER
from delivery.stages import _pr
from github import issues
from tests.factory.fakegh import changes
from tests.factory.stubs import GOOD, TARGET, World

ALL = pipeline.discover()
FOUND = {name: ALL[name] for name in ("ci", "merge")}
WITH_MOVES = FOUND | {"moves": ALL["moves"]}
WITH_CHECK = FOUND | {"check": ALL["check"]}


@contextlib.contextmanager
def world(state, **cfg):
    """(world, item in `state` with a green PR that is up to date and touches one plain file)."""
    with World(**cfg) as w:
        changes.install(w.server, TARGET)
        item = w.put(state)
        w.checks(item, "success")
        yield w, item


def tick(w, item, found=FOUND):
    """One tick without failures; returns the item's Status."""
    report = w.tick(found)
    assert report.failed == [], report.failed
    return w.status(item)


def pull(w, item):
    return w.server.pulls[contracts.parse_ref(w.claim(item)["pr"])]


def runs(w, item, *found):
    """The check runs of the PR's last commit, as (name, conclusion); None: still running."""
    w.server.check_runs[(TARGET, pull(w, item)["head"]["sha"])] = [
        {"name": n, "status": "completed" if c else "in_progress", "conclusion": c} for n, c in found
    ]


def issue(w, item):
    return w.server.issues[w.ctx().issue(item)]


def assert_done(w, item):
    assert w.status(item) == STATE.DONE
    assert (issue(w, item)["state"], issue(w, item)["state_reason"]) == ("closed", "completed")
    assert w.claim(item)["outcome"] == "done" and not w.fields(item).get(WORKER)


def assert_sent_back(w, item, by, text):
    assert w.status(item) == STATE.SENT_BACK and w.fields(item)[ROUNDS] == 1
    last = contracts.feedback(w.ctx(), item)
    assert last["by"] == by and text in last["reasons"][0], last
    assert issue(w, item)["state"] == "open" and w.server.merged == []


# ---- CI ----


def test_red_ci_is_sent_back():
    with world(STATE.CI) as (w, item):
        w.checks(item, "failure")
        tick(w, item)
        assert_sent_back(w, item, "ci", "`ci` ended in failure")


def test_red_past_max_rounds_is_blocked():
    with world(STATE.CI, max_rounds=1) as (w, item):
        w.checks(item, "failure")
        w.ctx().write_fields(item, {ROUNDS: 1})
        assert tick(w, item) == STATE.BLOCKED and w.fields(item)[BLOCK_REASON] == REASON.KEEPS_FAILING


def test_ci_waits_for_every_required_check_and_only_those():
    with world(STATE.CI) as (w, item):
        w.server.pr.required = ["ci", "lint"]
        assert tick(w, item) == STATE.CI  # lint has not reported
        runs(w, item, ("ci", "success"), ("lint", None))
        assert tick(w, item) == STATE.CI  # lint is running
        runs(w, item, ("ci", "success"), ("lint", "success"), ("optional", "failure"), ("slow", None))
        assert tick(w, item) == STATE.MERGING


def test_a_failed_check_counts_when_another_never_reports():
    with world(STATE.CI) as (w, item):
        w.server.pr.required = ["ci", "lint", "types"]
        runs(w, item, ("ci", "failure"), ("types", None))
        assert tick(w, item) == STATE.CI  # types is running: it may fail too
        runs(w, item, ("ci", "failure"), ("types", "failure"))
        tick(w, item)
        assert_sent_back(w, item, "ci", "`ci`")
        assert len(contracts.feedback(w.ctx(), item)["reasons"]) == 2


def test_your_merge_waits_until_github_knows_of_a_conflict():
    with world(STATE.CI) as (w, item):
        w.levels[TARGET] = 0
        pull(w, item)["mergeable"] = None
        assert tick(w, item) == STATE.CI
        pull(w, item)["mergeable"] = True
        assert tick(w, item) == STATE.YOUR_MERGE


def test_a_conflict_while_ci_waits_is_sent_back():
    with world(STATE.CI) as (w, item):
        runs(w, item)
        pull(w, item)["mergeable"] = None
        assert tick(w, item) == STATE.CI
        pull(w, item)["mergeable"] = False
        tick(w, item)
        assert_sent_back(w, item, "merge", "conflicts with main")


def test_a_conflict_with_green_checks_is_sent_back_at_any_level():
    for level in (0, 1):
        with world(STATE.CI) as (w, item):
            w.levels[TARGET] = level
            pull(w, item)["mergeable"] = False
            tick(w, item)
            assert_sent_back(w, item, "merge", "conflicts with main")


# ---- who merges ----


def test_green_at_level_1_merges_and_closes():
    with world(STATE.CI) as (w, item):
        assert tick(w, item) == STATE.MERGING
        tick(w, item)
        assert_done(w, item)
        assert w.server.merged == [(TARGET, 1, "squash")] and w.server.rebased == []


def test_level_0_is_your_merge_with_or_without_checks():
    for found in ([("ci", "success")], []):
        with world(STATE.CI) as (w, item):
            w.levels[TARGET], w.server.pr.required = 0, []
            runs(w, item, *found)
            assert tick(w, item) == STATE.YOUR_MERGE and w.server.merged == []


def test_level_0_still_waits_for_and_sends_back_its_checks():
    with world(STATE.CI) as (w, item):
        w.levels[TARGET], w.server.pr.required = 0, []
        runs(w, item, ("ci", None))
        assert tick(w, item) == STATE.CI
        runs(w, item, ("ci", "failure"))
        tick(w, item)
        assert_sent_back(w, item, "ci", "`ci`")


def test_a_check_no_longer_required_is_your_merge():
    with world(STATE.CI) as (w, item):
        w.server.pr.required = []
        assert tick(w, item) == STATE.YOUR_MERGE


def test_protected_paths_are_your_merge():
    plain = [{"filename": f"src/{i}.py"} for i in range(150)]
    for last in (
        {"filename": ".github/workflows/ci.yml"},
        {"filename": "CLAUDE.md"},  # the rules file, from the config's protected_paths
        {"filename": "docs/old.yml", "previous_filename": ".github/old.yml"},  # moved out of a protected folder
    ):
        with world(STATE.CI) as (w, item):
            w.server.pr.files = [*plain, last]  # on the second page
            assert tick(w, item) == STATE.YOUR_MERGE, last
            assert "protected path" in w.events()[-1]["why"]


def test_more_files_than_github_lists_is_your_merge():
    with world(STATE.CI) as (w, item):
        w.server.pr.files = [{"filename": f"src/{i}.py"} for i in range(3000)]
        assert tick(w, item) == STATE.YOUR_MERGE


# ---- Your merge ----


def test_your_merge_waits_for_the_human_then_done():
    with world(STATE.YOUR_MERGE) as (w, item):
        assert tick(w, item) == STATE.YOUR_MERGE and w.server.merged == []
        pull(w, item).update(state="closed", merged=True)
        tick(w, item)
        assert_done(w, item)


def test_a_human_merge_during_ci_ends_done():
    with world(STATE.CI) as (w, item):
        pull(w, item).update(state="closed", merged=True)
        assert tick(w, item) == STATE.YOUR_MERGE
        tick(w, item)
        assert_done(w, item)


# ---- Merging ----


def test_behind_is_rebased_and_merged_only_when_green_again():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.behind = 2
        assert tick(w, item) == STATE.MERGING and len(w.server.rebased) == 1
        assert tick(w, item) == STATE.MERGING and w.server.merged == []  # the new commit has no checks yet
        w.checks(item, "success")
        tick(w, item)
        assert_done(w, item)
        assert len(w.server.rebased) == 1


def test_the_merge_commit_closes_only_the_ticket():
    with world(STATE.MERGING) as (w, item):
        pull(w, item)["title"] = "Fix #3 in the parser"
        title, message = _pr.merge_message(w.ctx(), item, pull(w, item))
        assert (title, message) == ("Fix issue #3 in the parser (#1)", "Closes lab/work#1")


def test_red_after_the_rebase_is_sent_back():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.behind = 1
        tick(w, item)
        w.checks(item, "failure")
        tick(w, item)
        assert_sent_back(w, item, "ci", "`ci`")


def test_a_rebase_conflict_is_sent_back():
    for error, mergeable in (("merge conflict between base and head", None), ("Something went wrong", False)):
        with world(STATE.MERGING) as (w, item):
            w.server.pr.behind, w.server.pr.rebase_error = 1, error
            pull(w, item)["mergeable"] = mergeable
            tick(w, item)
            assert_sent_back(w, item, "merge", "conflicts with main")


def test_another_rebase_error_is_tried_again():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.behind, w.server.pr.rebase_error = 1, "Something went wrong"
        assert len(w.tick(FOUND).failed) == 1 and w.status(item) == STATE.MERGING
        w.server.pr.rebase_error = None
        assert tick(w, item) == STATE.MERGING and len(w.server.rebased) == 1


def test_merging_asks_again_who_may_merge():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.files = [{"filename": ".github/workflows/ci.yml"}]
        assert tick(w, item) == STATE.YOUR_MERGE and w.server.merged == []
        pull(w, item).update(state="closed", merged=True)
        tick(w, item)
        assert_done(w, item)


def test_a_human_gets_only_a_green_pr_without_conflict():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.files = [{"filename": ".github/workflows/ci.yml"}]
        runs(w, item, ("ci", None))
        assert tick(w, item) == STATE.MERGING
        w.checks(item, "failure")
        tick(w, item)
        assert_sent_back(w, item, "ci", "`ci`")
    with world(STATE.MERGING) as (w, item):
        w.server.pr.files = [{"filename": ".github/workflows/ci.yml"}]
        w.server.pr.behind, w.server.pr.rebase_error = 1, "merge conflict between base and head"
        tick(w, item)
        assert_sent_back(w, item, "merge", "conflicts with main")


def test_a_kill_after_the_merge_is_finished_by_the_next_tick():
    with world(STATE.MERGING) as (w, item):
        w.server.routes.insert(0, ("PATCH", re.compile(r".*/issues/\d+$"), lambda *_: (422, {"message": "boom"})))
        assert len(w.tick(FOUND).failed) == 1 and pull(w, item)["merged"] and w.status(item) == STATE.MERGING
        del w.server.routes[0]
        tick(w, item)
        assert_done(w, item)
        assert len(w.server.merged) == 1


def test_github_closing_the_ticket_at_the_same_moment_is_fine():
    with world(STATE.MERGING) as (w, item):

        def github_was_first(*_):
            issue(w, item).update(state="closed", state_reason="completed")
            return 422, {"message": "Validation Failed"}

        w.server.route("PATCH", r"/repos/([\w.-]+/[\w.-]+)/issues/(\d+)", github_was_first)
        tick(w, item)
        assert_done(w, item)


def test_a_ticket_closed_just_before_the_merge_is_not_merged():
    """The person closes it after the moves stage looked, so only the merge stage can see it."""
    for reason in issues.CLOSE_REASONS:
        with world(STATE.MERGING) as (w, item):
            issues.close(w.core, *w.ctx().issue(item), reason)
            assert tick(w, item) == STATE.MERGING and w.server.merged == [] and not pull(w, item)["merged"], reason
            assert tick(w, item, WITH_MOVES) == STATE.DROPPED and w.server.merged == [], reason
            assert w.claim(item)["outcome"] and not w.fields(item).get(WORKER)


def test_the_ticket_is_read_after_everything_else_the_merge_asks():
    with world(STATE.MERGING) as (w, item):
        asked, send = [], w.core._send
        w.core._send = lambda method, path, *a, **k: asked.append((method, path)) or send(method, path, *a, **k)
        tick(w, item)
        merge = next(i for i, (method, path) in enumerate(asked) if method == "PUT" and path.endswith("/merge"))
        assert asked[merge - 1][0] == "GET" and asked[merge - 1][1].endswith("/issues/1"), asked[: merge + 1]


def test_killed_after_the_merge_a_ticket_that_github_closed_ends_done():
    with world(STATE.MERGING) as (w, item):

        def killed(*_):
            issue(w, item).update(state="closed", state_reason="completed")  # by GitHub, for the "Closes" line
            raise KeyboardInterrupt

        w.server.routes.insert(0, ("PATCH", re.compile(r".*/issues/\d+$"), killed))
        with contextlib.suppress(KeyboardInterrupt):
            w.tick(WITH_MOVES)
        assert pull(w, item)["merged"] and issue(w, item)["state"] == "closed" and w.status(item) == STATE.MERGING
        del w.server.routes[0]
        tick(w, item, WITH_MOVES)
        assert_done(w, item)
        assert len(w.server.merged) == 1


def test_a_person_who_merges_from_your_merge_ends_it_done():
    with world(STATE.YOUR_MERGE) as (w, item):
        pull(w, item).update(state="closed", merged=True)
        issue(w, item).update(state="closed", state_reason="completed")  # by GitHub, for the "Closes" line
        tick(w, item, WITH_MOVES)
        assert_done(w, item)
        assert w.server.merged == []


def test_a_pr_closed_without_a_merge_is_blocked():
    for state in (STATE.CI, STATE.MERGING):
        with world(state) as (w, item):
            pull(w, item)["state"] = "closed"
            assert tick(w, item) == STATE.BLOCKED and w.fields(item)[BLOCK_REASON] == REASON.NEEDS_DECISION


# ---- only what the checker passed is merged ----

COMMIT = "no record of which commit passed"
OTHER = "what passed the check is commit"


def push(w, item, message="one more", diff="+one more\n"):
    """A commit that somebody else adds to the PR's branch."""
    head = pull(w, item)["head"]
    messages, held = w.server.pr.holds_of(head["sha"])
    new = f"{head['sha']}-pushed"
    w.server.pr.holds[new] = ([*messages, message], held + diff)
    pull(w, item)["head"] = {**head, "sha": new}


def said(w, item):
    """The comments that say why the ticket went back to be checked."""
    found = issues.comments(w.core, *w.ctx().issue(item))
    return [c["body"] for c in found if c["body"].startswith("<!-- factory:check-again")]


def assert_checked_again(w, item, why):
    assert w.status(item) == STATE.CHECKING and w.server.merged == [] and not pull(w, item)["merged"]
    assert len(said(w, item)) == 1 and why in said(w, item)[0], said(w, item)
    claim = w.claim(item)
    assert claim["outcome"] is None and claim["session"] is None and not w.fields(item).get(ROUNDS)


def test_a_commit_pushed_after_the_pass_is_not_merged():
    for state in (STATE.CI, STATE.MERGING):
        with world(state) as (w, item):
            push(w, item)
            w.checks(item, "success")
            tick(w, item)
            assert_checked_again(w, item, OTHER)


def test_a_commit_pushed_after_the_pass_is_not_offered_to_a_person_either():
    with world(STATE.CI) as (w, item):
        w.levels[TARGET] = 0
        push(w, item)
        w.checks(item, "success")
        tick(w, item)
        assert_checked_again(w, item, OTHER)


def test_a_commit_that_arrives_during_the_merge_is_not_merged():
    with world(STATE.MERGING) as (w, item):
        send = w.core._send

        def arrives(method, path, *a, **k):
            if method == "PUT" and path.endswith("/merge"):
                push(w, item)
            return send(method, path, *a, **k)

        w.core._send = arrives
        assert len(w.tick(FOUND).failed) == 1 and w.server.merged == [] and w.status(item) == STATE.MERGING
        w.core._send = send
        w.checks(item, "success")
        tick(w, item)
        assert_checked_again(w, item, OTHER)


def test_a_commit_pushed_before_the_rebase_is_caught():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.behind = 1
        push(w, item)
        tick(w, item)
        assert w.server.rebased == []
        assert_checked_again(w, item, OTHER)


def test_a_commit_pushed_after_the_rebase_is_caught():
    with world(STATE.MERGING) as (w, item):
        w.server.pr.behind = 1
        tick(w, item)
        assert len(w.server.rebased) == 1
        push(w, item)
        w.checks(item, "success")
        tick(w, item)
        assert_checked_again(w, item, OTHER)


def test_the_factorys_rebase_is_merged_without_a_second_check():
    with world(STATE.MERGING) as (w, item):
        judged = pull(w, item)["head"]["sha"]
        for _ in range(2):  # main may move again while the checks of the first rebase run
            w.server.pr.behind = 1
            assert tick(w, item, WITH_CHECK) == STATE.MERGING
        assert pull(w, item)["head"]["sha"] == f"{judged}-rebased-rebased"
        w.checks(item, "success")
        tick(w, item, WITH_CHECK)
        assert_done(w, item)
        assert not said(w, item) and w.runner.started == []
        assert len(contracts.notes(w.ctx(), item, "checker-verdict")) == 1


FILES = "diff --git a/a.py b/a.py\nindex 1111..2222 100644\n@@ -1 +1 @@ def f():\n-a\n+b\n"
BINARY = "diff --git a/i.png b/i.png\nindex 3333..4444 100644\nBinary files a/i.png and b/i.png differ\n"
REBASED = FILES.replace("1111..2222", "7777..8888").replace("-1 +1", "-9 +9")  # main changed a.py too


def passed_and_head(w, item, passed, head):
    """What the judged commit holds, and what the commit that is on the PR now holds: (commit messages, diff) each."""
    sha = pull(w, item)["head"]["sha"]
    w.server.pr.holds |= {sha: passed, "other": head}
    pull(w, item)["head"] = {**pull(w, item)["head"], "sha": "other"}
    w.checks(item, "success")
    tick(w, item)


def test_any_difference_but_the_base_is_checked_again():
    for messages, diff in (
        (["work", "an empty commit"], FILES + BINARY),
        (["work", "Merge branch 'main'"], FILES + BINARY),  # a merge commit that arrives is a commit too
        (["work"], FILES.replace("+b", "+c") + BINARY),
        (["work"], FILES.replace("100644", "100755") + BINARY),
        (["work"], FILES.replace("2222", "9999") + BINARY),  # main left a.py alone, so its blob id has to stay
        (["work"], FILES.replace("-1 +1", "-9 +9") + BINARY),  # and the place of the change
        (["work"], REBASED.replace("def f():", "def g():") + BINARY),  # moved to another function
        (["work"], FILES + BINARY.replace("4444", "5555")),
        (["work"], FILES + BINARY.replace("3333..4444", "5555..6666")),
        (["work"], FILES),
    ):
        with world(STATE.MERGING) as (w, item):
            passed_and_head(w, item, (["work"], FILES + BINARY), (messages, diff))
            assert_checked_again(w, item, OTHER)
    with world(STATE.MERGING) as (w, item):  # bytes that are not UTF-8 all read alike
        passed_and_head(w, item, (["work"], FILES.replace("+b", "+\ufffd")), (["work"], REBASED.replace("+b", "+\ufffd")))
        assert_checked_again(w, item, OTHER)


def test_a_rebase_that_drops_a_merge_commit_is_merged():
    with world(STATE.MERGING) as (w, item):
        passed_and_head(w, item, (["work", "Merge branch 'main'"], FILES + BINARY), (["work"], REBASED + BINARY))
        assert_done(w, item)
        assert not said(w, item)


def test_every_return_to_checking_says_why():
    with world(STATE.CI) as (w, item):
        head = dict(pull(w, item)["head"])
        for n in (1, 2):  # the same commit is pushed, taken off again after its check, and pushed again
            pull(w, item)["head"] = {**head, "sha": "other"}
            w.checks(item, "success")
            assert tick(w, item) == STATE.CHECKING and len(said(w, item)) == n
            contracts.add_note(w.ctx(), item, "checker-verdict", GOOD["checker-verdict"] | {"commit": head["sha"]}, "PASS")
            w.ctx().move(item, STATE.CI, "checker PASS")
            pull(w, item)["head"] = head


def test_a_passed_commit_that_github_cannot_compare_is_checked_again():
    with world(STATE.MERGING) as (w, item):
        w.server.routes.insert(0, ("GET", re.compile(r".*/compare/.*"), lambda *_: (404, {"message": "Not Found"})))
        push(w, item)
        w.checks(item, "success")
        tick(w, item)
        assert_checked_again(w, item, OTHER)


def test_a_pass_without_a_commit_is_checked_before_it_is_merged():
    for state in (STATE.CI, STATE.MERGING):
        with world(state) as (w, item):
            comment, note = contracts.notes(w.ctx(), item, "checker-verdict")[-1]
            old = contracts.render_note("checker-verdict", note | {"commit": None}, "PASS").replace('"commit": null, ', "")
            assert '"commit"' not in old
            issues.edit_comment(w.core, w.ctx().issue(item)[0], comment, old)
            w.checks(item, "success")
            tick(w, item)
            assert_checked_again(w, item, COMMIT)


def test_a_new_pass_of_the_late_commit_is_merged():
    """The whole way round with the real check stage, twice: each check is a session of its own, and it records its commit."""
    with world(STATE.CI) as (w, item):
        for n in (1, 2):
            push(w, item, f"late {n}")
            w.checks(item, "success")
            assert tick(w, item, WITH_CHECK) == STATE.CHECKING
            assert tick(w, item, WITH_CHECK) == STATE.CHECKING  # the session starts
            assert tick(w, item, WITH_CHECK) == STATE.CI
            assert [Path(d).name.partition("-checker-")[2] for _, d in w.runner.started] == ["0.1", "0.2"][:n]
            assert contracts.notes(w.ctx(), item, "checker-verdict")[-1][1]["commit"] == pull(w, item)["head"]["sha"]
        w.checks(item, "success")
        assert tick(w, item, WITH_CHECK) == STATE.MERGING
        tick(w, item, WITH_CHECK)
        assert_done(w, item)
        assert not w.claim(item)["counts"].get("checker-retries")


# ---- split parents ----


def test_a_split_parent_is_closed_here_with_refinement_on_or_off():
    for switch in ("on", "off"):
        with World(refinement=switch) as w:
            parent, *children = [w.put(STATE.READY, title=t) for t in ("Lines", "One", "Two")]
            numbers = [contracts.key(c)[1] for c in children]
            contracts.add_note(w.ctx(), parent, "split", {"children": numbers}, "Split")
            for child in children:
                assert tick(w, parent) == STATE.READY
                w.gh.items[child] |= {"Status": STATE.DONE, "Code status": STATE.DONE}
            assert tick(w, parent) == STATE.DONE and issue(w, parent)["state_reason"] == "completed", switch
            assert [(e["what"], e["to"]) for e in w.events()] == [("21", STATE.DONE)]


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                bad = 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(bad)
