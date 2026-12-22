"""Shaping and the Ready gate, with a stub shaper session. Run: `tests/run-all.sh --noclaude v1_shaping`."""

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1 import contracts, gate, ontology, stages
from lib.v1.contracts import JOB, PRIORITY, SIZE, STATE, TARGET_REPO, VALUE, WORKER
from lib.v1.gh import hierarchy, issues
from tests.v1.fakegh.hierarchy import page
from tests.v1.stubs import GOOD, STAGES, TARGET, WORK, World, answer, failure

SHAPING = {"shaping": stages.discover()["shaping"]}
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
        return f"work.ticket.{number}"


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
        w.runner.script("shaper", answer("shaper", ticket=ticket(blocked_by=[contracts.key(near)[1]])))
        w.go(2)
        issue, fields = w.issue(item), w.fields(item)
        assert w.status(item) == STATE.READY and w.moves(item) == [("16", "Shaping", "Ready")]
        assert issue["type"]["name"] == "Bug" and issue["title"] == TICKET["title"]
        assert issue["body"].startswith("### Problem\n\nNo line number.\n\n### How to reproduce\n\n")
        assert "\n- [ ] The output names the line (verify: test: tests/test_lines.py)\n" in issue["body"]
        assert gate.original(issue["body"]) == before
        assert (fields[PRIORITY], fields[SIZE], fields[TARGET_REPO]) == ("p2", "S", TARGET) and WORKER not in fields
        assert blockers(w, issue["number"]) == [contracts.key(near)[1]]
        assert w.events()[-1]["tokens"] == 100 and w.claim(item)["outcome"] == "passed the Ready gate"
        # what the session was given
        got = w.inputs()
        assert got["repo"] == TARGET and got["seconds"] == w.cfg["limits_seconds"]["shaping"] and "last-try.md" not in got["files"]
        assert "What text." in got["files"]["idea.md"] and "Only for Markdown" in got["files"]["idea.md"]
        assert "factory:claim" not in got["files"]["idea.md"]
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


# ---- tries ----


def test_refused_once_is_shaped_again():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        before = w.issue(item)["body"]
        w.runner.script("shaper", refused())
        w.go(2)
        assert w.status(item) == STATE.SHAPING and w.moves(item) == [("17", "Shaping", "Shaping")]
        w.go(2)
        last = w.inputs()["files"]["last-try.md"]
        assert "section 'How to reproduce' is missing or empty" in last and "### Problem" in last
        assert w.status(item) == STATE.READY and len(w.runner.started) == 2
        assert gate.original(w.issue(item)["body"]) == before and before in w.inputs()["files"]["idea.md"]  # kept once, not nested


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
        assert w.status(item) == STATE.RETHINK and w.moves(item) == [("19", "Shaping", "Rethink")]
        assert "failed twice" in w.events()[-1]["why"] and len(w.runner.started) == 2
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
        w.runner.script("shaper", failure("timeout"), failure("usage-limit", reset), failure("api-error"))
        w.go(8)
        assert w.status(item) == STATE.SHAPING and len(w.runner.started) == 2 and WORKER not in w.fields(item)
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
        assert blockers(w, n) == [other, n + 1, n + 2] and blockers(w, n + 1) == [] and blockers(w, n + 2) == [n + 1, other]
        assert [i["title"] for i in hierarchy.sub_issues(w.core, WORK, n)] == ["One", "Two"]
        assert w.moves(one) == [("15b", "New", "Shaping"), ("16", "Shaping", "Ready")] and len(w.runner.started) == 1
        assert w.issue(one)["type"]["name"] == "Bug" and w.issue(item)["type"]["name"] == "Feature"
        have = w.fields(two)
        assert (have[PRIORITY], have[SIZE], have[TARGET_REPO], have[VALUE], have["Source"]) == ("p2", "S", TARGET, 3, "you")
        assert contracts.notes(w.ctx(), item, "split")[0][1] == {"children": [n + 1, n + 2]}
        for number in (n + 1, n + 2):
            issues.close(w.core, WORK, number, "completed")
        w.go(1)
        assert w.status(item) == STATE.DONE and w.issue(item)["state_reason"] == "completed"
        assert w.moves(item)[-1] == ("21", "Ready", "Done")


def test_a_split_parent_waits_while_a_child_is_open_or_dropped():
    with Shop() as w:
        item = w.put(STATE.SHAPING)
        n = contracts.key(item)[1]
        w.runner.script("shaper", split(child("One"), child("Two")))
        w.go(2)
        issues.close(w.core, WORK, n + 1, "completed")
        w.go(1)
        assert w.status(item) == STATE.READY and w.issue(item)["state"] == "open"
        issues.close(w.core, WORK, n + 2, "not_planned")
        w.go(1)
        assert w.status(item) == STATE.READY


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
        assert gate.problems(w.ctx(), item) == [] and w.issue(item)["body"].count("<details>") == 1

    assert killed_at_each_write(lambda: [answer("shaper")], check) > 6


def test_a_refused_try_is_counted_once_after_a_kill_at_any_write():
    def check(w, item, n):
        assert w.status(item) == STATE.RETHINK and len(w.runner.started) == 2, (n, w.status(item), w.runner.started)

    assert killed_at_each_write(lambda: [refused(), refused()], check) > 10


def test_a_split_survives_a_kill_at_any_write():
    orphans = []

    def check(w, item, n):
        kids = hierarchy.sub_issues(w.core, WORK, contracts.key(item)[1])
        assert [k["title"] for k in kids] == ["One", "Two"] and len(w.runner.started) == 1, n
        for i in (item, *(w.child(k["number"]) for k in kids)):
            assert w.status(i) == STATE.READY and WORKER not in w.fields(i), (n, i, w.fields(i))
        assert blockers(w, contracts.key(item)[1]) == [k["number"] for k in kids]
        assert blockers(w, kids[1]["number"]) == [kids[0]["number"]]
        assert contracts.notes(w.ctx(), item, "split")[-1][1]["children"] == [k["number"] for k in kids], n
        if len(w.server.issues) > 3:
            orphans.append(n)
            assert len(w.gh.items) == 3  # the one left behind is on no board

    assert killed_at_each_write(lambda: [split(child("One"), child("Two", after=[0]))], check) > 20
    assert len(orphans) == 2, orphans  # the gap the module names: once per child


# ---- the gate ----


def test_what_the_gate_refuses():
    good = "### Problem\n\nx\n\n### How to reproduce\n\ny\n\n### Done when\n\n- [ ] It works (verify: command: make test)"
    cases = {
        "": [],
        "'How to reproduce' is missing": [("### How to reproduce\n\ny\n\n", "")],
        "'Problem' is missing": [("\n\nx\n", "\n\n")],
        "has no lines": [("- [ ] It works (verify: command: make test)", "")],
        "does not say how": [(" (verify: command: make test)", "")],
        "'- [x] It works": [("[ ]", "[x]")],
        "'- [ ] It works (verify: hope": [("command", "hope")],
        "verified by a test or command": [("command", "review")],
    }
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
        assert found(good.replace("\n", "\r\n") + "\r\n") == []  # saved in GitHub's web editor
        assert "Priority is not set" in found(**{PRIORITY: None}) and "Size is not set" in found(**{SIZE: None})
        assert (
            "Target repo is not set" in found(**{TARGET_REPO: None})
            and "does not work on lab/other" in found(**{TARGET_REPO: "lab/other"})[0]
        )
        assert "issue type Idea is not a job type" in found(kind="Idea")[0] and "issue type None" in found(kind=None)[0]


def test_a_section_may_hold_headings_and_the_old_text_is_no_section():
    onto = ontology.default()
    t = ticket(sections={"Problem": "```\n### Setup\n```", "How to reproduce": "y"})
    old = "### Problem\n\nold\n\n### Done when\n\n- nothing"
    body = gate.render(onto, t, old)
    names = onto.jobtypes[JOB.FIX]["required-sections"]
    got = gate.sections(body, names)
    assert (
        got["Problem"] == "```\n### Setup\n```"
        and got["Done when"] == "- [ ] The output names the line (verify: test: tests/test_lines.py)"
    )
    assert gate.original(body) == old and gate.original(gate.render(onto, t, gate.original(body))) == old
    assert gate.original(body.replace("\n", "\r\n")) == old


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
    text = (ROOT / "agents" / "v1" / "shaper.md").read_text()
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
