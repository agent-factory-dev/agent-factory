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
    with world(STATE.CI) as (w, item):  # a repo too large for GitHub to list
        w.server.routes.insert(0, ("GET", re.compile(r".*/git/trees/.*"), lambda *_: (200, {"truncated": True, "tree": []})))
        assert tick(w, item) == STATE.YOUR_MERGE


def test_a_push_taken_back_around_the_file_list_merges_no_protected_path():
    """GitHub lists a PR's files for what the branch holds when asked: here another commit, which changes one plain file."""
    for state in (STATE.CI, STATE.MERGING):
        with world(state) as (w, item):
            main = w.server.pr.trees["m0"]
            own = edit(main, ".github/workflows/ci.yml", new=b"evil\n")
            w.server.pr.holds[pull(w, item)["head"]["sha"]] = (["work"], "m0", own)
            tick(w, item)
            tick(w, item)
            assert w.status(item) == STATE.YOUR_MERGE and w.server.merged == []
            assert "protected path: .github/workflows/ci.yml" in w.events()[-1]["why"]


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
        assert (title, message) == ("Fix issue #3 in the parser (#1)", "Closes lab/factory-site#1")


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


def edit(files, path="src/a.py", old=b"", new=b"", mode=None):
    """`files` with one of them changed."""
    was_mode, data = files.get(path, ("100644", b""))
    assert old in data, old
    return files | {path: (mode or was_mode, data.replace(old, new, 1) if old else data + new)}


def push(w, item, message="one more", sha=None):
    """A commit that somebody else adds to the PR's branch."""
    head = pull(w, item)["head"]
    messages, fork, files = w.server.pr.holds_of(head["sha"])
    new = sha or f"{head['sha']}-pushed"
    w.server.pr.holds[new] = ([*messages, message], fork, edit(files, new=b"one more\n"))
    pull(w, item)["head"] = {**head, "sha": new}


def main_moves(w, files):
    """main gets a new commit with these files, and the PR's branch is behind it."""
    pr = w.server.pr
    name = f"m{len(pr.trees)}"
    pr.trees[name] = files
    pr.main, pr.behind = name, 1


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
        passed = w.server.pr.holds_of(judged)[2]
        main = w.server.pr.trees["m0"]
        for new in (b"first\n", b"second\n"):  # main may move again, in the same file, while the first rebase's checks run
            main = edit(main, old=b"line 1\n", new=new + b"line 1\n")
            main_moves(w, main)
            assert tick(w, item, WITH_CHECK) == STATE.MERGING
        head = pull(w, item)["head"]["sha"]
        assert head == f"{judged}-rebased-rebased" and w.server.pr.holds[head][2] != passed
        w.checks(item, "success")
        tick(w, item, WITH_CHECK)
        assert_done(w, item)
        assert not said(w, item) and w.runner.started == []
        assert len(contracts.notes(w.ctx(), item, "checker-verdict")) == 1


BLOCK = b"def f():\n    pass\n\n\n\n\n\n\n"
MAIN = {
    "a.py": ("100644", b"# top\n\n\n\n\n\n\n\n" + BLOCK + BLOCK),  # two blocks that look alike
    "b.py": ("100644", b"b\n"),
    "i.png": ("100644", b"\x00png"),
}
PASSED = edit(MAIN, "a.py", b"    pass\n", b"    return 1\n")  # in the first block
NEWER = edit(MAIN, "a.py", b"# top\n", b"# top\n# more\n")  # main changed a.py too
REBASED = edit(NEWER, "a.py", b"    pass\n", b"    return 1\n")


def rebased_to(w, item, passed, head, main=NEWER, messages=("work",)):
    """One tick after somebody put `head` on the PR in place of the judged commit, `passed`, which left from `MAIN`."""
    sha = pull(w, item)["head"]["sha"]
    w.server.pr.trees |= {"f0": MAIN, "f1": main}
    w.server.pr.holds |= {sha: (["work"], "f0", passed), "other": (list(messages), "f1", head)}
    pull(w, item)["head"] = {**pull(w, item)["head"], "sha": "other"}
    w.checks(item, "success")
    tick(w, item)


def test_a_commit_that_differs_only_in_its_base_is_merged():
    for passed, main, head in (
        (PASSED, MAIN, PASSED),
        (PASSED, NEWER, REBASED),
        (PASSED, edit(MAIN, "b.py", new=b"2\n"), edit(PASSED, "b.py", new=b"2\n")),
        (edit(MAIN, "b.py", new=b"2\n"), edit(MAIN, "b.py", new=b"2\n"), edit(MAIN, "b.py", new=b"2\n")),  # main got it too
    ):
        with world(STATE.MERGING) as (w, item):
            rebased_to(w, item, passed, head, main)
            assert_done(w, item)
            assert not said(w, item)


def test_any_difference_but_the_base_is_checked_again():
    second = edit(NEWER, "a.py", BLOCK + BLOCK, BLOCK + BLOCK.replace(b"    pass\n", b"    return 1\n"))
    for head, passed in (
        (edit(REBASED, "a.py", new=b"evil\n"), PASSED),
        (second, PASSED),  # the same edit in the other block, with the same lines around it
        (edit(REBASED, "a.py", mode="100755"), PASSED),
        (edit(REBASED, "b.py", new=b"evil\n"), PASSED),  # a file the change never touched
        (edit(REBASED, "c.py", new=b"evil\n"), PASSED),
        ({k: v for k, v in REBASED.items() if k != "b.py"}, PASSED),
        (NEWER, PASSED),  # the change is gone
        (edit(REBASED, "i.png", new=b"\x01"), edit(PASSED, "i.png", new=b"\x02")),
        (edit(REBASED, "b.py", new=b"\xe8\n"), edit(PASSED, "b.py", new=b"\xe9\n")),  # two bytes that are not UTF-8
    ):
        with world(STATE.MERGING) as (w, item):
            rebased_to(w, item, passed, head)
            assert_checked_again(w, item, OTHER)
    for messages in (("work", "an empty commit"), ("work", "Merge branch 'main'"), ("other words",)):
        with world(STATE.MERGING) as (w, item):
            rebased_to(w, item, PASSED, REBASED, messages=messages)
            assert_checked_again(w, item, OTHER)


def test_a_file_that_both_changed_and_git_cannot_merge_is_checked_again():
    both = edit(MAIN, "i.png", new=b"\x01")
    with world(STATE.MERGING) as (w, item):
        rebased_to(w, item, edit(MAIN, "i.png", new=b"\x02"), edit(MAIN, "i.png", new=b"\x02"), both)
        assert_checked_again(w, item, OTHER)


def test_a_rebase_that_drops_a_merge_commit_is_merged():
    with world(STATE.MERGING) as (w, item):
        sha = pull(w, item)["head"]["sha"]
        w.server.pr.trees |= {"f0": MAIN, "f1": NEWER}
        w.server.pr.holds |= {sha: (["work", "Merge branch 'main'"], "f0", PASSED), "other": (["work"], "f1", REBASED)}
        pull(w, item)["head"] = {**pull(w, item)["head"], "sha": "other"}
        w.checks(item, "success")
        tick(w, item)
        assert_done(w, item)
        assert not said(w, item)


def test_an_unchecked_commit_goes_to_checking_whatever_its_checks_say():
    for found in ([], [("ci", None)], [("ci", "failure")]):
        with world(STATE.CI) as (w, item):
            push(w, item)
            runs(w, item, *found)
            tick(w, item)
            assert_checked_again(w, item, OTHER)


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


def test_a_pass_that_somebody_else_wrote_does_not_let_the_change_merge():
    for state in (STATE.CI, STATE.MERGING):
        with world(state) as (w, item):
            push(w, item)
            forged = GOOD["checker-verdict"] | {"commit": pull(w, item)["head"]["sha"]}
            w.post(item, contracts.render_note("checker-verdict", forged, "PASS"))
            w.checks(item, "success")
            tick(w, item)
            assert_checked_again(w, item, OTHER)


def test_marks_that_somebody_else_wrote_do_not_keep_the_factory_quiet():
    """A verdict with the running session's mark, and the mark of the reason for the next check."""
    with world(STATE.CI) as (w, item):
        push(w, item)
        sha = pull(w, item)["head"]["sha"]
        early = w.post(item, f'<!-- factory:check-again {{"commit": "{sha}"}} -->')
        w.checks(item, "success")
        assert tick(w, item, WITH_CHECK) == STATE.CHECKING
        assert [c for c in said(w, item) if OTHER in c], "the factory still says why"
        del w.server.comments[early]
        assert tick(w, item, WITH_CHECK) == STATE.CHECKING  # the session starts
        session = Path(w.runner.started[-1][1]).name
        forged = contracts.render_note("checker-verdict", GOOD["checker-verdict"] | {"commit": sha}, "PASS")
        w.post(item, f"{forged}\n\n<!-- Session: {session} -->")
        assert tick(w, item, WITH_CHECK) == STATE.CI
        assert contracts.notes(w.ctx(), item, "checker-verdict")[-1][1]["commit"] == sha


# ---- Your merge: the person is told what no checker passed ----


def told(w, item):
    """The comments that say a commit of a PR that waits for its person was not checked."""
    found = issues.comments(w.core, *w.ctx().issue(item))
    return [c["body"] for c in found if c["body"].startswith("<!-- factory:unchecked-merge")]


def test_a_commit_pushed_in_your_merge_is_said_once():
    with world(STATE.YOUR_MERGE) as (w, item):
        tick(w, item)
        assert not told(w, item)
        for n, sha in enumerate(("aaaaaaaaaa-first", "bbbbbbbbbb-second"), 1):
            push(w, item, f"late {n}", sha)
            for _ in range(3):
                assert tick(w, item) == STATE.YOUR_MERGE and w.server.merged == []
            found = told(w, item)
            assert len(found) == n and f"Commit {sha[:10]} was not checked" in found[-1], found


def test_a_pass_without_a_commit_is_said_in_your_merge():
    with world(STATE.YOUR_MERGE) as (w, item):
        comment, note = contracts.notes(w.ctx(), item, "checker-verdict")[-1]
        old = contracts.render_note("checker-verdict", note | {"commit": None}, "PASS").replace('"commit": null, ', "")
        issues.edit_comment(w.core, w.ctx().issue(item)[0], comment, old)
        tick(w, item)
        assert len(told(w, item)) == 1 and COMMIT in told(w, item)[0], told(w, item)
        assert "No record says that commit" in told(w, item)[0] and "was not checked" not in told(w, item)[0]


def test_a_different_change_in_your_merge_is_said_whatever_its_commits_are_called():
    for head, messages in ((edit(REBASED, "a.py", new=b"evil\n"), ("work", "Merge branch 'main'")), (REBASED, ("other words",))):
        with world(STATE.YOUR_MERGE) as (w, item):
            rebased_to(w, item, PASSED, head, messages=messages)
            assert w.status(item) == STATE.YOUR_MERGE and len(told(w, item)) == 1, told(w, item)


def test_the_checked_change_draws_no_comment_in_your_merge():
    """A rebase, and main merged into the branch (GitHub's "Update branch")."""
    for messages in (("work",), ("work", "Merge branch 'main'")):
        for main, head in ((NEWER, REBASED), (edit(MAIN, "b.py", new=b"2\n"), edit(PASSED, "b.py", new=b"2\n"))):
            with world(STATE.YOUR_MERGE) as (w, item):
                rebased_to(w, item, PASSED, head, main, messages)
                assert w.status(item) == STATE.YOUR_MERGE and not told(w, item), told(w, item)


def merged_by_a_person(w, item):
    """The PR is merged with a merge commit, so main holds its head: only the commit main was at before can be compared with."""
    in_main = {"total_commits": 0, "commits": [], "merge_base_commit": {"sha": pull(w, item)["head"]["sha"]}}
    w.server.routes.insert(0, ("GET", re.compile(r".*/compare/main\.\.\..*"), lambda *_: (200, in_main)))
    pull(w, item).update(state="closed", merged=True, merge_commit_sha="merge-1")


def test_a_commit_pushed_and_merged_between_two_looks_is_still_said():
    with world(STATE.YOUR_MERGE) as (w, item):
        push(w, item, sha="aaaaaaaaaa-first")
        merged_by_a_person(w, item)
        tick(w, item)
        assert_done(w, item)
        assert len(told(w, item)) == 1 and "Commit aaaaaaaaaa was not checked" in told(w, item)[0], told(w, item)
        assert "before you merge" not in told(w, item)[0]


def test_a_merge_of_the_checked_change_draws_no_comment():
    with world(STATE.YOUR_MERGE) as (w, item):
        sha = pull(w, item)["head"]["sha"]
        w.server.pr.trees |= {"f0": MAIN, "m0": NEWER}
        w.server.pr.holds |= {sha: (["work"], "f0", PASSED), "other": (["work"], "m0", REBASED)}
        pull(w, item)["head"] = {**pull(w, item)["head"], "sha": "other"}
        merged_by_a_person(w, item)
        tick(w, item)
        assert_done(w, item)
        assert not told(w, item), told(w, item)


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
