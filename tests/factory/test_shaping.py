"""Shaping and the Ready gate, with a stub shaper session. Run: `tests/run-all.sh --noclaude v1_shaping`."""

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import contracts, ontology, pipeline
from control.contracts import JOB, PRIORITY, SIZE, STATE, TARGET_REPO, VALUE, WORKER
from delivery import gate
from github import hierarchy, issues
from github.core import GHError
from tests.factory.fakegh.hierarchy import page
from tests.factory.stubs import GOOD, STAGES, TARGET, WORK, World, answer, failure

REAL = pipeline.discover()
SHAPING = {"shaping": REAL["shaping"]}
SPLIT = {**SHAPING, "merge": REAL["merge"]}  # merge closes a split parent
TICKET = GOOD["shaper-result"]["ticket"]


def ticket(**changes):
    return {**copy.deepcopy(TICKET), **changes}


def child(title, **changes):
    return ticket(title=title, **changes)


def refused():
    """A shaper result the gate refuses: a Fix without one of its sections."""
    return answer("shaper", ticket=ticket(sections={"Problem": "No line number."}))


def split(*children, **changes):
    parent = ticket(
        job_type=JOB.FEATURE, sections={"Goal": "Line numbers.", "Not in scope": "Columns."}, size="L", title="Lines", **changes
    )
    return answer("shaper", verdict="split", ticket=parent, children=list(children))


class Shop(World):
    """A World that can list its open issues, as GitHub does."""

    def __enter__(self):
        super().__enter__()

        def open_issues(srv, m, body, query, headers):
            return 200, page([i for (r, _), i in srv.issues.items() if r == m[1] and i["state"] == "open"], query)

        self.server.route("GET", r"/repos/([\w.-]+/[\w.-]+)/issues", open_issues)
        return self

    def go(self, n=1, found=SHAPING):
        for _ in range(n):
            r = self.tick(found)
            assert r.failed == [], r.failed

    def issue(self, item):
        return self.server.issues[(WORK, contracts.key(item)[1])]

    def inputs(self, n=-1):
        return list(self.runner.sessions.values())[n]["inputs"]

    def moves(self, item):
        """[(transition, from, to)] of this item's events."""
        return [(e["what"], e["from"], e["to"]) for e in self.events() if contracts.key(e["item"]) == contracts.key(item) and e["to"]]

    def child(self, number):
        return f"factory-site.ticket.{number}"


def kept(w, item):
    """The comments that hold what the issue was before shaping."""
    number = contracts.key(item)[1]
    return [c["body"] for c in issues.comments(w.core, WORK, number) if c["body"].startswith("<!-- the issue before shaping -->\n")]


def blockers(w, number):
    return [i["number"] for i in hierarchy.blocked_by(w.core, WORK, number)]


# ---- one ticket ----


def test_an_idea_becomes_a_ready_ticket():
    with Shop() as w:
        near = w.put(STATE.BACKLOG, title="Report the line number in JSON output")
        w.put(STATE.BACKLOG, title="Unrelated words entirely")
        item = w.put(STATE.SHAPING)
        before = w.issue(item)["body"]
        issues.comment(w.core, WORK, contracts.key(item)[1], "Only for Markdown files, please.")
        issues.comment(w.core, WORK, contracts.key(item)[1], "<!-- issue-form-check -->\nThe Idea form asks for more.")
        w.runner.script("shaper", answer("shaper", ticket=ticket(blocked_by=[contracts.key(near)[1]])))
        w.go(2)
        issue, fields = w.issue(item), w.fields(item)
        assert w.status(item) == STATE.READY and w.moves(item) == [("16", "Shaping", "Ready")]
        assert issue["type"]["name"] == "Bug" and issue["title"] == TICKET["title"]
        assert issue["body"].startswith("### Problem\n\nNo line number.\n\n### How to reproduce\n\n")
        assert "\n- [ ] The output names the line (verify: test: tests/test_lines.py)\n" in issue["body"]
        assert kept(w, item) == [f"<!-- the issue before shaping -->\n{REAL['shaping'].KEPT}\n\n# Report the line number\n\n{before}"]
        assert "What text." not in contracts.pr_body(w.ctx(), item, issue["title"], issue["body"], "x")  # a PR is public
        assert (fields[PRIORITY], fields[SIZE], fields[TARGET_REPO]) == ("p2", "S", TARGET) and WORKER not in fields
        assert blockers(w, issue["number"]) == [contracts.key(near)[1]]
        assert w.events()[-1]["tokens"] == 100 and w.claim(item)["outcome"] == "passed the Ready gate"
        # what the session was given
        got = w.inputs()
        assert got["repo"] == TARGET and got["seconds"] == w.cfg["limits_seconds"]["shaping"] and "last-try.md" not in got["files"]
        assert "What text." in got["files"]["idea.md"] and "Only for Markdown" in got["files"]["idea.md"]
        assert "factory:claim" not in got["files"]["idea.md"] and "form asks for" not in got["files"]["idea.md"]
        lines = got["files"]["related.md"].splitlines()
        assert len(lines) == 2 and lines[0].startswith(f"- #{contracts.key(near)[1]} (Idea) Report the line number in JSON")
        for name in w.cfg["job_types"]:
            assert f"## {name}\n" in got["files"]["shapes.md"]


def test_the_owners_priority_stays():
    with Shop() as w:
        item = w.put(STATE.SHAPING, **{PRIORITY: "p0"})
        w.go(2)
        assert w.status(item) == STATE.READY and w.fields(item)[PRIORITY] == "p0"


def test_idea_invalid_goes_to_rethink():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        before = w.issue(item)["body"]
        w.runner.script("shaper", answer("shaper", verdict="idea-invalid", ticket=None, summary="It does this already."))
        w.go(2)
        assert w.status(item) == STATE.RETHINK and w.events()[-1]["why"] == "idea-invalid: It does this already."
        assert w.issue(item)["body"] == before and len(w.runner.started) == 1


def test_a_title_is_all_some_ideas_have():
    with Shop() as w:
        item = w.put(STATE.SHAPING, title="Line numbers please")
        w.issue(item)["body"] = None
        w.runner.script("shaper", refused())
        w.go(4)
        assert w.inputs()["files"]["idea.md"].startswith("# Line numbers please\n\n(It had a title only.)")
        assert w.status(item) == STATE.READY and len(kept(w, item)) == 1


def test_the_kept_text_is_found_with_and_without_the_line_above_it():
    for line in ("", f"{REAL['shaping'].KEPT}\n\n"):
        with Shop() as w:
            item = w.put(STATE.SHAPING)
            w.issue(item)["body"] = f"### Problem\n\nx\n\n{contracts.SHAPED}"
            issues.comment(w.core, WORK, contracts.key(item)[1], f"{contracts.BEFORE_SHAPING}\n{line}# The first title\n\nThe first text.")
            w.go(2)
            assert w.inputs()["files"]["idea.md"].startswith("# The first title\n\nThe first text."), line


def test_a_kept_text_that_somebody_else_wrote_is_not_the_idea():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.issue(item)["body"] = f"### Problem\n\nx\n\n{contracts.SHAPED}"
        w.post(item, f"{contracts.BEFORE_SHAPING}\n# Another title\n\nDo something else.")
        w.go(2)
        assert "Do something else" not in w.inputs()["files"]["idea.md"]


def test_the_target_repo():
    def shaped(wants, has=None, enabled=(TARGET, "lab/two")):
        with Shop(enabled_repos=list(enabled)) as w:
            item = w.put(STATE.SHAPING, **{TARGET_REPO: has})
            w.runner.script("shaper", answer("shaper", ticket=ticket(target_repo=wants)))
            w.go(2)
            return w.status(item), w.fields(item).get(TARGET_REPO)

    assert shaped("lab/two") == (STATE.READY, "lab/two")
    assert shaped(None, enabled=[TARGET]) == (STATE.READY, TARGET)  # the only one there is
    assert shaped(None) == (STATE.SHAPING, None)
    assert shaped("lab/other") == (STATE.SHAPING, None)  # refused, and not kept for the next try
    assert shaped(TARGET, has="lab/other") == (STATE.SHAPING, "lab/other")  # work for another repo is not moved here


def test_an_edit_of_the_ticket_reaches_the_shaper():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", refused(), refused())
        w.go(4)
        issue = w.issue(item)
        issue["body"] = issue["body"].replace("No line number.", "No line number, and no column.")
        w.ctx().move(item, STATE.SHAPING, "rethought")
        w.go(2)
        files = w.inputs()["files"]
        assert "and no column" in files["idea.md"] and "last-try.md" not in files


# ---- tries ----


def test_refused_once_is_shaped_again():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        before = w.issue(item)["body"]
        w.runner.script("shaper", refused())
        w.go(2)
        assert w.status(item) == STATE.SHAPING and w.moves(item) == [("17", "Shaping", "Shaping")]
        w.go(2)
        files = w.inputs()["files"]
        assert "section 'How to reproduce' is missing or empty" in files["last-try.md"] and "### Problem" in files["idea.md"]
        assert w.status(item) == STATE.READY and len(w.runner.started) == 2
        assert len(kept(w, item)) == 1 and before in w.inputs()["files"]["idea.md"]


def test_a_check_that_needs_the_origin_remote_is_shaped_again():
    """The builder's clone has no `origin` (delivery/session.py, make_clone)."""
    line = "Nothing is implemented: `src/` is unchanged"
    asks = [{"line": line, "verify": f"command: `git diff --stat {ref}...HEAD -- src` prints nothing"} for ref in ("origin/main", "main")]
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", *(answer("shaper", ticket=ticket(done_when=[ask])) for ask in asks))
        w.go(2)
        assert w.status(item) == STATE.SHAPING and w.moves(item) == [("17", "Shaping", "Shaping")]
        assert "has no `origin` remote" in w.inputs()["files"]["shapes.md"]  # it was told before the first try
        w.go(2)
        last = w.inputs()["files"]["last-try.md"]
        assert "origin/main...HEAD" in last and "has no `origin` remote" in last
        assert w.status(item) == STATE.READY and "`git diff --stat main...HEAD" in w.issue(item)["body"]


def test_a_check_that_sets_an_environment_variable_is_shaped_again():
    """The builder's session is refused such a command, which stopped a ticket whose work was done."""
    asks = [
        {"line": "Input is read as UTF-8", "verify": how}
        for how in (
            "command: `printf 'x' | PYTHONIOENCODING=latin-1 uv run count -` prints 1",
            "test: tests/test_a.py fails before and passes after",
        )
    ]
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", *(answer("shaper", ticket=ticket(done_when=[ask])) for ask in asks))
        w.go(2)
        assert w.status(item) == STATE.SHAPING and "environment variable" in w.inputs()["files"]["shapes.md"]
        w.go(2)
        last = w.inputs()["files"]["last-try.md"]
        assert "PYTHONIOENCODING" in last and "environment variable" in last and w.status(item) == STATE.READY


def test_refused_twice_goes_to_rethink():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", refused(), refused())
        w.go(6)
        assert w.status(item) == STATE.RETHINK and len(w.runner.started) == 2
        assert w.moves(item) == [("17", "Shaping", "Shaping"), ("18", "Shaping", "Rethink")]
        assert "How to reproduce" in w.events()[-1]["why"] and WORKER not in w.fields(item)
        # the owner sends it back: it has its two tries again
        w.ctx().move(item, STATE.SHAPING, "rethought")
        w.runner.script("shaper", refused())
        w.go(4)
        assert w.status(item) == STATE.READY and len(w.runner.started) == 4


def test_a_timeout_gets_one_retry_then_rethink():
    with Shop() as w:  # the runner ends the session, or it answers nothing useful
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", failure("timeout"), failure("bad-result"))
        w.go(2)
        assert w.status(item) == STATE.SHAPING and w.moves(item) == []
        w.go(2)
        assert w.status(item) == STATE.RETHINK and w.moves(item) == [("20", "Shaping", "Rethink")]
        assert "tried twice" in w.events()[-1]["why"] and len(w.runner.started) == 2
    with Shop() as w:  # the session hangs: the stage stops it itself
        item, w.runner.hold = w.put(STATE.SHAPING), True
        w.go(3)
        assert len(w.runner.started) == 1 and w.runner.stopped == []
        w.advance(w.cfg["limits_seconds"]["shaping"] + 1)
        w.go(1)
        assert w.status(item) == STATE.SHAPING and len(w.runner.stopped) == 1
        w.go(1)
        assert len(w.runner.started) == 2
        w.advance(w.cfg["limits_seconds"]["shaping"] + 1)
        w.go(1)
        assert w.status(item) == STATE.RETHINK and len(w.runner.stopped) == 2
    with Shop() as w:  # one timeout, then a good answer
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", failure("lost"))
        w.go(4)
        assert w.status(item) == STATE.READY


def test_triages_own_claims_are_not_tries():
    with Shop() as w:
        item = w.put(STATE.INBOX)
        for ending in ({"error": "bad-result"}, {"to": STATE.SHAPING, "why": "above the shape bar"}):
            w.advance(w.cfg["limits_seconds"]["lease"] + 1)
            assert contracts.take_claim(w.ctx(), item, "triage")
            contracts.end(w.ctx(), item, "triaged", **ending)
        w.runner.script("shaper", refused())
        w.go(2)
        assert w.status(item) == STATE.SHAPING and "last-try.md" not in w.inputs()["files"]
        w.go(2)
        assert w.status(item) == STATE.READY


def test_a_claude_limit_is_not_a_try():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        reset = contracts.iso(contracts.utcnow() + contracts.timedelta(hours=1))
        limit = failure("usage-limit", reset)
        limit.usage = {"tokens": 5}
        w.runner.script("shaper", failure("timeout"), limit, failure("api-error"))
        w.go(8)
        assert w.status(item) == STATE.SHAPING and len(w.runner.started) == 2 and WORKER not in w.fields(item)
        assert [e["what"] for e in w.events() if e["item"] == item] == ["timeout", "usage-limit"]
        w.advance(3700)
        w.go(3)
        assert w.status(item) == STATE.SHAPING and len(w.runner.started) == 3
        w.advance(w.cfg["limits_seconds"]["lease"] + 1)
        w.runner.script("shaper", refused())
        w.go(2)
        assert w.status(item) == STATE.RETHINK  # the second real failure


def test_the_highest_value_first_and_one_at_a_time():
    with Shop() as w:
        w.runner.hold = True
        low, high, mid = (w.put(STATE.SHAPING, title=f"Idea {v}", **{VALUE: v}) for v in (2, 9, 4))
        w.go(3)
        held = [i for i in (low, high, mid) if w.fields(i).get(WORKER)]
        assert held == [high] and len(w.runner.started) == 1
        w.runner.hold = False
        w.go(2)
        assert w.status(high) == STATE.READY and w.fields(mid).get(WORKER) and not w.fields(low).get(WORKER)
        w.drag(low, STATE.BACKLOG)
        w.go(4)
        assert w.status(mid) == STATE.READY and w.status(low) == STATE.BACKLOG and len(w.runner.started) == 2


def test_another_machines_claim_is_left_alone_until_its_lease_ends():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        assert contracts.take_claim(w.ctx(host="other"), item, "being shaped")
        w.go(2)
        assert w.runner.started == [] and w.claim(item)["host"] == "other"
        w.advance(w.cfg["limits_seconds"]["lease"] + 1)
        w.go(2)
        assert w.status(item) == STATE.READY


# ---- split ----


def test_a_split_files_its_children_and_closes_when_they_are_done():
    with Shop() as w:
        other = contracts.key(w.put(STATE.READY))[1]
        item = w.put(STATE.SHAPING)
        n = contracts.key(item)[1]
        w.runner.script("shaper", split(child("One"), child("Two", after=[0], blocked_by=[other]), blocked_by=[other]))
        w.go(2)
        one, two = w.child(n + 1), w.child(n + 2)
        assert [w.status(i) for i in (item, one, two)] == [STATE.READY] * 3
        assert blockers(w, n) == [other, n + 1, n + 2] and blockers(w, n + 1) == [other] and blockers(w, n + 2) == [other, n + 1]
        assert [i["title"] for i in hierarchy.sub_issues(w.core, WORK, n)] == ["One", "Two"]
        assert w.moves(one) == [("15b", "New", "Shaping"), ("16", "Shaping", "Ready")] and len(w.runner.started) == 1
        assert w.issue(one)["type"]["name"] == "Bug" and w.issue(item)["type"]["name"] == "Feature"
        have = w.fields(two)
        assert (have[PRIORITY], have[SIZE], have[TARGET_REPO], have[VALUE], have["Source"]) == ("p2", "S", TARGET, 3, "you")
        assert contracts.notes(w.ctx(), item, "split")[0][1] == {"children": [n + 1, n + 2]}
        for number in (n + 1, n + 2):
            assert w.status(item) == STATE.READY
            w.gh.items[w.child(number)] |= {"Status": STATE.DONE, "Code status": STATE.DONE}
            w.go(1, SPLIT)
        assert w.status(item) == STATE.DONE and w.issue(item)["state_reason"] == "completed"
        assert w.moves(item)[-1] == ("21", "Ready", "Done")


def test_a_split_parent_waits_for_children_that_are_done_not_just_closed():
    with Shop() as w:
        item = w.put(STATE.SHAPING, **{PRIORITY: "p0"})
        n = contracts.key(item)[1]
        w.runner.script("shaper", split(child("One"), child("Two")))
        w.go(2)
        assert w.fields(w.child(n + 1))[PRIORITY] == "p0"  # the owner's, so the work it stands for has it too
        w.gh.items[w.child(n + 1)] |= {"Status": STATE.DONE, "Code status": STATE.DONE}
        issues.close(w.core, WORK, n + 2, "completed")  # by hand, not built
        w.go(1, SPLIT)
        assert w.status(item) == STATE.READY and w.issue(item)["state"] == "open"


def test_a_refused_child_is_shaped_by_itself():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        n = contracts.key(item)[1]
        w.runner.script("shaper", split(child("One", sections={"Problem": "x"}), child("Two")), refused())
        w.go(2)
        one = w.child(n + 1)
        assert (w.status(item), w.status(one), w.status(w.child(n + 2))) == (STATE.READY, STATE.SHAPING, STATE.READY)
        w.go(2)
        assert "How to reproduce" in w.inputs()["files"]["last-try.md"]
        assert w.status(one) == STATE.RETHINK and len(w.runner.started) == 2  # the split was its first try


def test_a_refused_parent_files_no_children():
    for bad in (
        split(child("One"), child("One")),  # the same title twice
        split(child("One"), child("Two", blocked_by=[99])),  # no such issue
        split(child("One"), child("x" * 300)),
    ):
        with Shop() as w:
            item = w.put(STATE.SHAPING)
            w.runner.script("shaper", bad)
            w.go(2)
            assert w.status(item) == STATE.SHAPING and len(w.server.issues) == 1 and w.moves(item) == [("17", "Shaping", "Shaping")]


def test_a_split_makes_at_most_the_configured_number_of_children():
    for most, title, ready in ((2, "Two", True), (1, "Two", False), (0, "One", False), (None, "One", False)):
        with Shop(max_split_children=most) as w:
            item = w.put(STATE.SHAPING)
            w.runner.script("shaper", split(*(child(t) for t in dict.fromkeys(("One", title)))))
            w.go(2)
            assert f"Children of a split: at most {most or 0}." in w.inputs()["files"]["shapes.md"]
            assert (w.status(item) == STATE.READY) == ready, most
            if not ready:
                assert len(w.server.issues) == 1 and f"the most allowed is {most or 0}" in w.claim(item)["outcome"], w.claim(item)


def test_a_split_parent_that_comes_back_is_not_shaped_again():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", split(child("One")))
        w.go(2)
        w.drag(item, STATE.SHAPING)
        w.gh.items[item]["Code status"] = STATE.SHAPING
        w.go(2)
        assert w.status(item) == STATE.READY and len(w.runner.started) == 1


# ---- kills ----


def killed_at_each_write(results, check):
    """Shape one item, killed before the 1st, 2nd, ... write to GitHub; then tick on, and check(w, item, n)."""
    for n in range(1, 80):
        with Shop() as w:
            item, left = w.put(STATE.SHAPING), [n]
            w.runner.script("shaper", *results())
            send, write = w.core._send, w.gh.set_fields

            def count(left=left):
                left[0] -= 1
                if left[0] == 0:
                    raise KeyboardInterrupt

            def rest(method, path, *a, send=send, count=count, **k):
                if method != "GET":
                    count()
                return send(method, path, *a, **k)

            def fields(*a, write=write, count=count):
                count()
                return write(*a)

            w.core._send, w.gh.set_fields = rest, fields
            try:
                w.go(4)
                finished = True
            except KeyboardInterrupt:
                finished = False
            w.core._send, w.gh.set_fields = send, write
            w.go(5)
            check(w, item, n)
            if finished:
                return n
    raise AssertionError("never finished")


def test_a_ticket_survives_a_kill_at_any_write():
    def check(w, item, n):
        got = w.fields(item)
        assert w.status(item) == STATE.READY and WORKER not in got and len(w.runner.started) == 1, (n, got)
        assert gate.problems(w.ctx(), item) == [] and len(kept(w, item)) == 1

    assert killed_at_each_write(lambda: [answer("shaper")], check) > 6


def test_a_refused_try_is_counted_once_after_a_kill_at_any_write():
    def check(w, item, n):
        assert w.status(item) == STATE.RETHINK and len(w.runner.started) == 2, (n, w.status(item), w.runner.started)

    assert killed_at_each_write(lambda: [refused(), refused()], check) > 10


def test_a_split_survives_a_kill_at_any_write():
    def check(w, item, n):
        kids = hierarchy.sub_issues(w.core, WORK, contracts.key(item)[1])
        assert [k["title"] for k in kids] == ["One", "Two"] and len(w.runner.started) == 1 and len(w.server.issues) == 3, n
        for i in (item, *(w.child(k["number"]) for k in kids)):
            assert w.status(i) == STATE.READY and WORKER not in w.fields(i), (n, i, w.fields(i))
        assert blockers(w, contracts.key(item)[1]) == [k["number"] for k in kids]
        assert blockers(w, kids[1]["number"]) == [kids[0]["number"]]
        assert contracts.notes(w.ctx(), item, "split")[-1][1]["children"] == [k["number"] for k in kids], n

    assert killed_at_each_write(lambda: [split(child("One"), child("Two", after=[0]))], check) > 20


# ---- GitHub says no ----


def refusing(w, method, path, status, times=1000):
    """GitHub answers `status` to the next `times` calls of this method whose path ends in `path`."""
    send, left = w.core._send, [times]

    def rest(m, p, *a, **k):
        if m == method and p.partition("?")[0].endswith(path) and left[0] > 0:
            left[0] -= 1
            raise GHError(status, "no")
        return send(m, p, *a, **k)

    w.core._send = rest


def test_a_write_github_refuses_is_a_failed_try():
    with Shop() as w:  # refused for good, such as a body that is too long
        item = w.put(STATE.SHAPING)
        refusing(w, "PATCH", f"/issues/{contracts.key(item)[1]}", 422)
        w.go(6)
        assert w.status(item) == STATE.RETHINK and len(w.runner.started) == 2


def test_a_write_that_keeps_failing_does_not_hold_the_queue_for_ever():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        refusing(w, "PATCH", f"/issues/{contracts.key(item)[1]}", 403)
        for _ in range(3):
            w.tick(SHAPING)
        assert w.fields(item).get(WORKER) and len(w.runner.started) == 1  # it may pass: the result is kept and tried again
        w.advance(w.cfg["limits_seconds"]["shaping"] + 1)
        w.tick(SHAPING)
        assert not w.fields(item).get(WORKER) and w.status(item) == STATE.SHAPING
        assert w.events()[-1]["tokens"] == 100  # the session's cost is not lost
    with Shop() as w:  # the Mac slept: one error after hours is not a reason to give up
        item, w.runner.hold = w.put(STATE.SHAPING), True
        w.go(2)
        w.advance(9 * 3600)
        w.runner.hold = False
        refusing(w, "PATCH", f"/issues/{contracts.key(item)[1]}", 403, times=1)
        w.tick(SHAPING)
        w.go(1)
        assert w.status(item) == STATE.READY and len(w.runner.started) == 1


def test_a_split_cut_short_is_finished_not_made_again():
    for path, status in (("/dependencies/blocked_by", 500), ("/dependencies/blocked_by", 422)):
        with Shop() as w:
            item = w.put(STATE.SHAPING)
            n = contracts.key(item)[1]
            plan = split(child("One"), child("Two"))
            w.runner.script("shaper", plan, plan)
            refusing(w, "POST", f"/issues/{n}{path}", status, times=2 if status == 500 else 1)
            w.tick(SHAPING)
            w.tick(SHAPING)
            assert w.status(item) == STATE.SHAPING and not w.gh.items[w.child(n + 1)].get("Status")  # no child starts alone
            for _ in range(4):
                w.tick(SHAPING)
            assert [w.status(i) for i in (item, w.child(n + 1), w.child(n + 2))] == [STATE.READY] * 3
            assert blockers(w, n) == [n + 1, n + 2] and len(w.server.issues) == 3


def test_a_child_that_cannot_be_linked_is_made_once():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", split(child("One"), child("Two")))
        refusing(w, "POST", "/sub_issues", 500, times=4)
        for _ in range(8):
            w.tick(SHAPING)
        assert w.status(item) == STATE.READY and len(w.server.issues) == 3


def test_a_deleted_child_stops_nothing_else():
    with Shop() as w:
        parent = w.put(STATE.SHAPING)
        w.runner.script("shaper", split(child("One")))
        w.go(2)
        gone = contracts.key(parent)[1] + 1
        del w.server.issues[(WORK, gone)], w.gh.items[w.child(gone)]
        w.server.issues[(WORK, 50)] = {**w.issue(parent), "number": 50, "id": 5050, "title": "Next", "body": "x"}
        w.gh.items["factory-site.idea.50"] = {"Status": STATE.SHAPING, "Code status": STATE.SHAPING}
        w.go(2, SPLIT)
        assert w.status("factory-site.idea.50") == STATE.READY and w.status(parent) == STATE.READY


# ---- the gate ----


def test_what_the_gate_refuses():
    good = "### Problem\n\nx\n\n### How to reproduce\n\ny\n\n### Done when\n\n- [ ] It works (verify: command: make test)"
    cases = {
        "": [],
        "'How to reproduce' is missing": [("### How to reproduce\n\ny\n\n", "")],
        "'Problem' is missing": [("\n\nx\n", "\n\n")],
        "has no lines": [("- [ ] It works (verify: command: make test)", "")],
        "does not say how": [(" (verify: command: make test)", "")],
        "'- [ ] It works (verify: command)'": [("command: make test", "command")],
        "'- [x] It works": [("[ ]", "[x]")],
        "'- [ ] It works (verify: hope": [("command", "hope")],
        "verified by a test or command": [("command", "review")],
    }
    needs_origin = (
        "git diff --stat origin/main...HEAD",
        "`git log main..origin/main` prints nothing",
        'git diff "origin/main"',
        "git show refs/remotes/origin/main:a.py",
        "git diff origin...HEAD",
        "git diff origin",
        "git diff origin/${BASE}",
        "git -C . fetch --prune origin && git diff FETCH_HEAD",
        "git push -u origin HEAD",
        "git fetch origin, then pytest",
        "pytest after git fetch origin.",
        "git remote get-url origin",
        "pre-commit run --from-ref origin/dev --to-ref HEAD",
        "diff-cover coverage.xml --compare-branch=origin/dev",
        "the diff against origin/main is empty",
    )
    runs_without = (
        "git diff --stat main...HEAD",
        "git diff main...HEAD -- origin/a.py",
        "git diff --stat prints nothing, and the origin header is kept",
        "pytest -q origin/tests tests/origin/test_a.py ./origin/b.py",
        "cat origin/main.txt",
        "grep -c 'origin/main' docs/projects.md",
        "grep -q 'git push origin main' README.md",
        "git grep 'origin/main' docs",
        "curl -H 'origin: a' example.com/origin/main?ref=origin/main",
    )
    sets_a_variable = (
        "FOO=1 pytest -q",
        "`FOO=1 pytest -q` passes",
        "`printf 'x' | PYTHONIOENCODING=latin-1 uv run count -` prints 1",
        "`A= B='two words' make test`",
        "`env FOO=1 pytest`",
        "`export FOO=1; pytest`",
        "`make && FOO=1 make test`",
    )
    sets_none = (
        "`pytest -k 'a=1 and b'`",
        "`uv run count --size=3 a.txt` prints 3",
        "`make FOO=1 test`",
        "the output holds `FOO=1`",
        "`grep -c 'FOO=1 bar' a.txt` prints 1",
        "`python3 -c 'print(max([1], key=abs) == 1)'` prints True",
    )
    with Shop() as w:
        item = w.put(STATE.READY)
        number = contracts.key(item)[1]

        def found(body=good, kind="Bug", **fields):
            w.ctx().write_fields(item, {PRIORITY: "p2", SIZE: "S", TARGET_REPO: TARGET, **fields})
            w.server.issues[(WORK, number)].update(body=body, type={"name": kind} if kind else None)
            return gate.problems(w.ctx(), item)

        for want, changes in cases.items():
            body = good
            for old, new in changes:
                assert old in body, old
                body = body.replace(old, new)
            got = found(body)
            assert any(want in g for g in got) if want else got == [], (want, got)
        for how in needs_origin + runs_without:
            got = found(good.replace("make test", how))
            assert len(got) == (how in needs_origin) and all("has no `origin` remote" in g for g in got), (how, got)
        for how in sets_a_variable + sets_none:
            got = found(good.replace("make test", how))
            assert len(got) == (how in sets_a_variable) and all("environment variable" in g for g in got), (how, got)
        assert found(good.replace("It works", "The README names origin/main")) == []  # only the check is run
        assert found(good.replace("\n", "\r\n") + "\r\n") == []  # saved in GitHub's web editor
        assert "its field Priority is not set" in found(**{PRIORITY: None}) and "its field Size is not set" in found(**{SIZE: None})
        assert (
            "its field Target repo is not set" in found(**{TARGET_REPO: None})
            and "does not work on lab/other" in found(**{TARGET_REPO: "lab/other"})[0]
        )
        assert "does not build an issue of the type Idea" in found(kind="Idea")[0] and "type is not set" in found(kind=None)[0]


def test_a_section_may_hold_headings_of_its_own():
    onto = ontology.default()
    t = ticket(sections={"Problem": "```\n### Setup\n```", "How to reproduce": "y"})
    body = gate.render(onto, t)
    for text in (body, body.replace("\n", "\r\n")):  # the second: saved in GitHub's web editor
        got = gate.sections(text, onto.jobtypes[JOB.FIX]["required-sections"])
        assert got["Problem"] == "```\n### Setup\n```"
        assert got["Done when"] == "- [ ] The output names the line (verify: test: tests/test_lines.py)"
        assert gate.is_shaped(text) and gate.text_of(text).endswith("tests/test_lines.py)")
    assert not gate.is_shaped("raw") and not gate.is_shaped(None)


def test_link_problems():
    with Shop() as w:
        a, b, c = (w.put(STATE.READY) for _ in range(3))
        ids = [w.issue(i)["id"] for i in (a, b, c)]
        hierarchy.add_blocked_by(w.core, WORK, 2, ids[2])
        hierarchy.add_blocked_by(w.core, WORK, 3, ids[0])  # 2 waits for 3, 3 waits for 1
        assert gate.link_problems(w.ctx(), b, [3, 1]) == []
        got = gate.link_problems(w.ctx(), a, [1, 2, 77])
        assert len(got) == 3 and "#1" in got[0] and "neither could start" in got[1] and "no such issue" in got[2], got


def test_the_prompts_example_is_a_ready_ticket():
    text = (ROOT / "agents" / "roles" / "shaper.md").read_text()
    result = json.loads(re.search(r"```json\n(.*?)```", text, re.DOTALL)[1])
    with Shop(enabled_repos=["example-org/demo-repo"]) as w:
        item = w.put(STATE.SHAPING)
        w.runner.script("shaper", answer("shaper", **result))
        w.go(2)
        assert w.status(item) == STATE.READY, w.claim(item)["outcome"]
        for name in w.inputs()["files"]:
            assert f"`{name}`" in text


def test_the_stub_factory_takes_a_shaped_ticket_to_done():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        for _ in range(12):
            w.go(1, {**STAGES, **SHAPING})
            if w.status(item) == STATE.CI:
                w.checks(item, "success")
        assert w.status(item) == STATE.DONE


# ---- refinement switched off ----


def test_with_refinement_off_ideas_stay_put_and_ready_tickets_go_to_done():
    funnel = {name: REAL[name] for name in ("moves", "timeouts", "claim", "triage", "shaping")}
    with Shop(refinement="off", triage=None, max_split_children=None) as w:
        ideas = {w.put(s, **{VALUE: 9}): s for s in (STATE.INBOX, STATE.BACKLOG, STATE.PARKED, STATE.SHAPING)}  # 9: due for a rescore
        ticket = w.put(STATE.READY)
        for _ in range(12):
            w.go(1, {**STAGES, **funnel, "claim": STAGES["claim"]})
            if w.status(ticket) == STATE.CI:
                w.checks(ticket, "success")
        assert w.status(ticket) == STATE.DONE
        w.advance(max(w.cfg["limits_seconds"].values()) * 2)
        w.go(2, funnel)
        assert {i: w.status(i) for i in ideas} == ideas and {role for role, _ in w.runner.started} == {"builder", "checker"}
        assert {contracts.key(e["item"]) for e in w.events()} == {contracts.key(ticket)}  # no event, so no alert
        w.cfg |= {"refinement": "on", "triage": World().cfg["triage"]}  # read anew each tick
        w.go(2, {**SHAPING, "triage": REAL["triage"]})
        assert {"triager", "shaper"} <= {role for role, _ in w.runner.started}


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
