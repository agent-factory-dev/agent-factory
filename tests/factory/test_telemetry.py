"""v1 telemetry tests: the metrics on a written-out run, the stage against the fake GitHub. Run: `tests/run-all.sh --noclaude v1_telemetry`."""

import base64
import io
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import cli, contracts, events, pipeline
from control.contracts import STATE
from reports import telemetry
from tests.factory.stubs import STAGES, TARGET, World, answer, failed_check, failure

T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
WEEKLY = pipeline.discover()["weekly"]


def e(minutes, item, frm="", to="", what="move", why="", tokens=0, cost=0):
    at = contracts.iso(T0 + timedelta(minutes=minutes))
    return {"ts": at, "item": item, "who": "code", "what": what, "from": frm, "to": to, "why": why, "tokens": tokens, "cost": cost}


# One run. Ticket 1 (Fix) is done after one send-back; ticket 2 (Feature) is dropped; Idea 3 is being shaped; ticket 4 is being built.
A, B, C, D = "factory-site.ticket.1", "factory-site.ticket.2", "factory-site.idea.3", "factory-site.ticket.4"
RUN = [
    e(0, "factory-site.idea.1", "Inbox", "Shaping"),
    e(30, "factory-site.idea.1", "Shaping", "Ready", tokens=100, cost=0.5),
    e(31, A, what="job-type", why="Fix"),
    e(40, A, "Ready", "Taken"),
    e(41, A, "Taken", "Building"),
    e(101, A, "Building", "Checking", tokens=1000, cost=2),
    e(111, A, "Checking", "Sent back", why="checker: no test", tokens=50),
    e(112, A, "Sent back", "Building"),
    e(132, A, "Building", "Checking", tokens=500),
    e(142, A, "Checking", "CI", tokens=50),
    e(145, A, "Merging", "CI", what="revert", why="not a move a human may make"),
    e(152, A, "CI", "Merging"),
    e(153, A, "Merging", "Done", why="merged"),
    e(154, A, what="merged-pr", why="lab/linkcheck#5 Report [the] line"),
    e(200, B, "Ready", "Taken"),
    e(201, B, what="job-type", why="Feature"),
    e(202, B, "Taken", "Building"),
    e(322, B, what="stuck", why="2 h 0 min in Building"),
    e(442, B, "Building", "Blocked", why="keeps-failing: over the budget"),
    e(500, B, "Blocked", "Dropped", what="close"),
    e(501, C, "Inbox", "Shaping"),
    e(502, "site.login.claude", what="usage-limit", why="2026-12-14T20:00:00+00:00"),
    e(510, D, "Ready", "Taken"),
    e(511, D, "Taken", "Building"),
]
END = T0 + timedelta(days=1)


def res(log=RUN, start=T0, end=END):
    return telemetry.results(log, start, end)


# ---- the metrics ----


def test_time_in_state():
    got = {s["state"]: (s["times"], s["median_seconds"] / 60, s["longest_seconds"] / 60) for s in res()["states"]}
    assert got["Building"] == (3, 60, 240), got  # 60, 20 and 240 minutes; ticket 4 has not left it
    assert got["Checking"] == (2, 10, 10) and got["CI"] == (1, 10, 10), got  # the undone drag did not cut the CI stay
    assert got["Ready"] == (1, 10, 10) and "Done" not in got, got


def test_rounds():
    r = res()
    assert r["rounds_per_done"] == 1 and [d["rounds"] for d in r["done"]] == [1]
    with World(max_rounds=1) as w:  # the round that goes over the limit is Blocked, not Sent back: it counts too
        item = w.put(STATE.CHECKING)
        contracts.send_back(w.ctx(), item, "checker", ["no test"])
        w.gh.items[item].update({"Status": STATE.CHECKING, "Code status": STATE.CHECKING})
        contracts.send_back(w.ctx(), item, "checker", ["still no test"])
        assert w.status(item) == STATE.BLOCKED
        assert len(telemetry.replay(w.events())[contracts.key(item)].rounds) == 2


def test_merge_rate():
    assert res()["merge_rate"] == 0.5 and res()["dropped"] == 1
    assert res(RUN[:14])["merge_rate"] == 1 and res(RUN[:5])["merge_rate"] is None
    parent = [e(600, "factory-site.ticket.9", "Ready", "Done", why="its children are done")]  # split: never claimed, so not a merge
    assert res(RUN + parent)["merge_rate"] == 0.5 and len(res(RUN + parent)["done"]) == 1


def test_tokens_cost_and_usage_per_job_type():
    r = res()
    got = {k["job_type"]: k for k in r["job_types"]}
    assert set(got) == {"Fix", "Feature"}, got
    assert (got["Fix"]["tokens"], got["Fix"]["cost"], got["Fix"]["done"]) == (1700, 2.5, 1)  # shaping counts for what it became
    assert got["Fix"]["session_seconds"] / 60 == 60 + 10 + 20 + 10  # not Shaping, which is also a queue
    assert (got["Feature"]["tokens"], got["Feature"]["session_seconds"] / 60) == (0, 240)
    assert r["usage_limits"] == 1 and r["stuck"] == 1
    later = [e(600, C, "Shaping", "Rethink", tokens=7), e(700, D, "Building", "Checking", tokens=9)]
    more = {k["job_type"]: k["tokens"] for k in res(RUN + later)["job_types"]}
    failing = [e(520, D, "Checking", "Blocked", why="keeps-failing: round 4 of at most 3: no test")]
    assert {k["job_type"]: k["rounds"] for k in res(RUN + failing)["job_types"]}[telemetry.UNKNOWN] == 1  # not done, still a round
    assert more["Idea"] == 7 and more[telemetry.UNKNOWN] == 9  # nobody wrote ticket 4's job type down yet


def test_a_period_has_only_its_own_events():
    r = res(start=T0 + timedelta(minutes=150), end=T0 + timedelta(minutes=300))
    assert [d["pr"] for d in r["done"]] == ["lab/linkcheck#5"] and r["dropped"] == 0
    assert [k["tokens"] for k in r["job_types"]] == [0] and {s["state"] for s in r["states"]} == {"Ready", "Taken", "CI", "Merging"} - {
        "Ready"
    }
    empty = res(start=END, end=END + timedelta(days=1))
    assert empty["done"] == [] and empty["job_types"] == [] and empty["states"] == []


def test_working_now_and_stuck():
    now = T0 + timedelta(minutes=571)
    assert telemetry.working(RUN, now) == [{"item": D, "job_type": telemetry.UNKNOWN, "state": "Building", "seconds": 3600, "stuck": False}]
    stuck = [*RUN, e(570, D, what="stuck", why="59 min in Building")]
    assert telemetry.working(stuck, now)[0]["stuck"]
    moved = [*stuck, e(571, D, "Building", "Checking")]
    assert not telemetry.working(moved, now)[0]["stuck"]


def test_a_spoiled_event_does_no_harm():
    with World():
        events.path().parent.mkdir(parents=True)
        odd = {**RUN[5], "tokens": "many", "cost": None}
        bare = {k: RUN[4][k] for k in ("ts", "item", "from", "to")}
        events.path().write_text("\n".join(["not json", json.dumps(odd), json.dumps(bare)]) + "\n")
        assert telemetry.last_week(T0 + timedelta(days=1))["results"]["done"] == []


# ---- the words ----


def test_summary_command_prints_the_week():
    with World():
        for x in RUN:
            shifted = contracts.iso(contracts.utcnow() - timedelta(days=1) + (contracts.when(x["ts"]) - T0))
            events.path().parent.mkdir(parents=True, exist_ok=True)
            with events.path().open("a") as f:
                f.write(json.dumps({**x, "ts": shifted}) + "\n")
        out = io.StringIO()
        assert cli.discover()["summary"].run(["--week"], out=out) == 0
        text = out.getvalue()
        assert text.startswith("1 ticket done, 1 dropped. Merge rate: 50%. Rounds of fixes per done ticket: 1.0. Stuck: 1 time."), text
        assert "- [linkcheck#5](https://github.com/lab/linkcheck/pull/5) Report \\[the\\] line (Fix, 1 round of fixes)" in text
        assert "| Fix | 1 | 1 | 1,700 | $2.50 | 1 h 40 min |" in text and "| Building | 3 | 1 h 0 min | 4 h 0 min |" in text, text


def test_a_public_page_names_no_pr_of_another_repo():
    text = telemetry.markdown(res(), only_repo="lab/public")
    assert "linkcheck" not in text and "Report" not in text and "1 more without a PR to show here" in text
    assert "linkcheck#5" in telemetry.markdown(res(), only_repo="Lab/LinkCheck")  # GitHub names ignore case
    assert "factory-site.ticket" not in telemetry.markdown(res())  # the site repo is private


# ---- the stage ----


def page_repo(w, page=None, checks="success"):
    """The routes of the target repo the weekly page needs. Returns its state: branches, and the files a PR changes."""
    s = w.server
    s.repos[TARGET] = {} if page is None else {"RESULTS.md": page}
    state = {"branches": {}, "changed": ["RESULTS.md"], "how": "added", "fork": False}

    def ref(srv, m, body, query, headers):
        name = body["ref"].removeprefix("refs/heads/")
        if name in state["branches"]:
            return 422, {"message": "Reference already exists"}
        state["branches"][name] = {"sha": body["sha"], "files": {}}
        return 201, {}

    def commit(srv, v):
        inp = v["input"]
        branch = state["branches"][inp["branch"]["branchName"]]
        assert inp["expectedHeadOid"] == branch["sha"]
        added = {a["path"]: base64.b64decode(a["contents"]).decode() for a in inp["fileChanges"]["additions"]}
        branch.update(sha=branch["sha"] + "+", files=added)
        return {"createCommitOnBranch": {"commit": {"oid": branch["sha"], "url": "x"}}}

    def listed(srv, m, body, query, headers):
        full = "stranger/linkcheck" if state["fork"] else TARGET
        q = dict(x.split("=") for x in query.split("&"))
        branch = q.get("head", ":").partition(":")[2]
        rows = [{**p, "head": {**p["head"], "repo": {"full_name": full}}} for (r, _), p in srv.pulls.items() if r == TARGET]
        for p in rows:
            srv.check_runs[(TARGET, p["head"]["sha"])] = [{"name": "ci", "status": "completed", "conclusion": checks}]
        return 200, [p for p in rows if q["state"] in ("all", p["state"]) and branch in ("", p["head"]["ref"])]

    def compare(srv, m, body, query, headers):  # a commit's diff (that of the PR which is on it), or where it left main
        if "diff" not in headers["Accept"]:
            return 200, {"merge_base_commit": {"sha": "m0"}}
        return 200, next(srv.diffs[k] for k, p in srv.pulls.items() if k[0] == TARGET and p["head"]["sha"] == m[1]).encode()

    def tree(srv, m, *_):  # "m0": where the branch left main. Any other commit changes what `state` says
        paths = state["changed"]
        was, now = {"added": ([], paths), "modified": (paths, paths), "renamed": (["OLD.md"], paths), "removed": (paths, [])}[state["how"]]
        rows = [{"path": p, "mode": "100644", "type": "blob", "sha": f"{m[1]}-{p}"} for p in (was if m[1] == "m0" else now)]
        return 200, {"truncated": False, "tree": rows}

    s.route("POST", f"/repos/{TARGET}/git/refs", ref)
    s.route("GET", rf"/repos/{TARGET}/git/ref/heads/(.+)", lambda srv, m, *_: (200, {"object": {"sha": state["branches"][m[1]]["sha"]}}))
    s.routes.insert(0, ("GET", re.compile(f"/repos/{TARGET}/pulls$"), listed))  # before the fake's own, which knows one branch only
    s.route(
        "GET", rf"/repos/{TARGET}/pulls/\d+/files", lambda *_: (200, [{"filename": f, "status": state["how"]} for f in state["changed"]])
    )
    s.route("GET", rf"/repos/{TARGET}/compare/main\.\.\.([\w.-]+)", compare)
    s.route("GET", rf"/repos/{TARGET}/git/trees/([\w.-]+)", tree)
    s.graphql_handlers.insert(0, ("CommitFiles", commit))
    return state


def full_pass():
    return answer("checker", lines=[{"line": f"line {n}", "met": True, "why": "seen"} for n in range(3)])


def limit_reached():
    return failure("usage-limit", contracts.iso(contracts.utcnow() - timedelta(days=1)))  # its reset is over


def results_prs(w):
    return [p for (r, _), p in w.server.pulls.items() if r == TARGET and p["head"]["ref"].startswith(WEEKLY.BRANCH)]


def one_week_later(w):
    """A site whose only ticket was done in the last full week. Returns the ticket."""
    WEEKLY._settled.clear()
    item = w.put(STATE.READY)
    w.runner.script("checker", failed_check())
    for _ in range(12):
        w.tick(STAGES)
    assert w.status(item) == STATE.CI
    w.checks(item, "success")
    for _ in range(3):
        w.tick(STAGES)
    assert w.status(item) == STATE.DONE
    w.advance(7 * 86400)
    return item


def tick(w):
    r = w.tick({"weekly": WEEKLY})
    assert r.failed == [], r.failed


def test_the_weekly_pr_is_opened_once_and_merged_on_green():
    with World(results_repo=TARGET) as w:
        state = page_repo(w)
        one_week_later(w)
        tick(w)
        (pr,) = results_prs(w)
        page = state["branches"][pr["head"]["ref"]]["files"]["RESULTS.md"]
        assert page.startswith("# Results\n") and page.count("## Week to ") == 1
        assert "1 ticket done, 0 dropped. Merge rate: 100%. Rounds of fixes per done ticket: 1.0." in page, page
        assert f"- [linkcheck#1](https://github.com/{TARGET}/pull/1) Report the line number (Fix, 1 round of fixes)" in page
        w.runner.hold = True
        w.runner.script("checker", full_pass())
        for _ in range(2):
            tick(w)
        assert not pr["merged"]  # the checker still runs, and only one was started
        assert [role for role, d in w.runner.started if "results-" in d] == ["checker"]
        (given,) = (s["inputs"]["files"] for d, s in w.runner.sessions.items() if "results-" in d)
        assert contracts.iso(telemetry.week(w.cfg, w.ctx().now())[1]) in given["ticket.md"] and "merged-pr" in given["events.jsonl"]
        w.runner.hold = False
        tick(w)
        assert pr["merged"] and len(results_prs(w)) == 1
        assert [(x["why"].split(": ")[1], x["tokens"]) for x in w.events() if x["what"] == WEEKLY.CHECKED] == [("PASS", 100)]
        tick(w)
        asked = len(w.server.requests)
        tick(w)
        assert len(results_prs(w)) == 1 and not [r for r in w.server.requests[asked:] if "pulls" in r[1]]  # settled: not asked again


def test_a_push_taken_back_before_the_merge_gives_the_checker_no_other_diff():
    with World(results_repo=TARGET) as w:
        page_repo(w)
        one_week_later(w)
        tick(w)
        (pr,) = results_prs(w)
        key, sha = (TARGET, pr["number"]), pr["head"]["sha"]  # the commit the PR is on when it is listed, and again at the merge
        own = w.server.diffs[key]
        w.server.diffs[key] = "+a line of the pushed commit only\n"  # between the two, the diff by PR number is another commit's
        by_commit = lambda *a: (200, own.encode() if "diff" in a[-1]["Accept"] else {"merge_base_commit": {"sha": "m0"}})
        w.server.routes.insert(0, ("GET", re.compile(rf"/repos/{TARGET}/compare/main\.\.\.{sha}$"), by_commit))
        w.runner.script("checker", full_pass())
        tick(w)
        (given,) = (s["inputs"]["files"]["diff.patch"] for d, s in w.runner.sessions.items() if "results-" in d)
        assert pr["merged"] and given == own, given


def test_a_person_merges_when_code_may_not():
    for level, checks, changed in ((0, "success", None), (1, "failure", None), (1, "success", ["RESULTS.md", "src/x.py"])):
        with World(results_repo=TARGET) as w:
            state = page_repo(w, checks=checks)
            one_week_later(w)
            w.levels[TARGET] = level
            state["changed"] = changed or state["changed"]
            for _ in range(3):
                tick(w)
            (pr,) = results_prs(w)
            assert not pr["merged"], (level, checks, changed)
    with World(results_repo=TARGET, protected_paths=["RESULTS.md"]) as w:
        page_repo(w)
        one_week_later(w)
        tick(w)
        tick(w)
        assert not results_prs(w)[0]["merged"]


def test_no_merge_without_a_checkers_pass():
    partial = answer("checker")  # one line judged, not all three
    cases = (
        ([answer("checker", verdict="FAIL", lines=full_pass().result["lines"], reasons=["a secret"])], False, 1),
        ([failure("lost"), full_pass()], True, 2),
        ([failure("lost"), failure("timeout")], False, 2),
        ([partial, partial], False, 2),
        ([failure("lost"), limit_reached(), full_pass()], True, 3),  # the usage limit is no failed try
    )
    for answers, merged, started in cases:
        with World(results_repo=TARGET) as w:
            page_repo(w)
            one_week_later(w)
            w.runner.script("checker", *answers)
            for _ in range(4):
                tick(w)
            assert results_prs(w)[0]["merged"] == merged, answers
            assert len([1 for _, d in w.runner.started if "results-" in d]) == started
            assert len([1 for x in w.events() if x["what"] == WEEKLY.CHECKED]) == started  # each told once, with its tokens
    for how, merged in (("modified", True), ("renamed", False), ("removed", False)):  # renamed: another file became the page
        with World(results_repo=TARGET) as w:
            state = page_repo(w)
            one_week_later(w)
            state["how"] = how
            w.runner.script("checker", full_pass())
            for _ in range(3):
                tick(w)
            assert results_prs(w)[0]["merged"] == merged, how


def test_a_push_taken_back_around_the_file_list_merges_no_other_file():
    """GitHub lists a PR's files for what the branch holds when asked: here another commit, which changes the page only."""
    for changed in (["RESULTS.md", "src/x.py"], ["src/x.py"]):
        with World(results_repo=TARGET) as w:
            state = page_repo(w)
            one_week_later(w)
            tick(w)
            state["changed"] = changed  # what the PR's commit holds
            listed = lambda *_: (200, [{"filename": "RESULTS.md", "status": "added"}])
            w.server.routes.insert(0, ("GET", re.compile(rf"/repos/{TARGET}/pulls/\d+/files$"), listed))
            w.runner.script("checker", full_pass())
            for _ in range(3):
                tick(w)
            assert not results_prs(w)[0]["merged"], changed


def test_the_usage_limit_starts_no_checker():
    with World(results_repo=TARGET) as w:
        page_repo(w)
        one_week_later(w)
        w.runner.script("checker", failure("usage-limit", contracts.iso(w.ctx().now() + timedelta(hours=2))), full_pass())
        for _ in range(3):
            tick(w)
        assert not results_prs(w)[0]["merged"] and len([1 for _, d in w.runner.started if "results-" in d]) == 1
        w.advance(3 * 3600)
        tick(w)
        assert results_prs(w)[0]["merged"]


def test_a_branch_without_a_date_or_a_refused_merge_stops_nothing():
    with World(results_repo=TARGET) as w:
        page_repo(w)
        one_week_later(w)
        odd = {"number": 90, "state": "open", "merged": False, "head": {"ref": WEEKLY.BRANCH + "typo", "sha": "s"}}
        w.server.pulls[(TARGET, 90)] = odd
        w.server.routes.insert(0, ("PUT", re.compile(rf"/repos/{TARGET}/pulls/\d+/merge$"), lambda *_: (405, {"message": "conflict"})))
        w.runner.script("checker", full_pass())
        for _ in range(3):
            tick(w)
        assert [p["merged"] for p in results_prs(w)] == [False, False]


def test_an_earlier_weeks_pr_is_still_merged():
    with World(results_repo=TARGET) as w:
        page_repo(w)
        one_week_later(w)
        w.runner.script("checker", full_pass())
        tick(w)
        w.advance(7 * 86400)  # nothing merged it in time, and the new week has no work
        tick(w)
        assert [p["merged"] for p in results_prs(w)] == [True]
        tick(w)
        assert len(results_prs(w)) == 1


def test_a_fact_github_never_gives_holds_the_page_for_a_day_only():
    with World(results_repo=TARGET, digest_weekday=telemetry.DAYS[datetime.now().weekday()], digest_time="00:00") as w:
        page_repo(w)
        item = one_week_later(w)
        w.server.routes.insert(
            0, ("GET", re.compile(rf"/repos/lab/factory-site/issues/{contracts.key(item)[1]}$"), lambda *_: (403, {"message": "Forbidden"}))
        )
        now = datetime.now()
        w.advance(-(now - now.replace(hour=0, minute=0, second=0)).total_seconds() + 3600)  # one hour after the cut-off
        tick(w)
        assert results_prs(w) == []
        w.advance(86400)
        tick(w)
        assert len(results_prs(w)) == 1


def test_a_forks_branch_of_the_same_name_is_not_ours():
    with World(results_repo=TARGET) as w:
        state = page_repo(w)
        one_week_later(w)
        tick(w)
        state["fork"] = True
        state["branches"].clear()
        tick(w)
        assert not any(p["merged"] for p in results_prs(w)) and len(results_prs(w)) == 2


def test_a_kill_between_the_branch_and_the_pr_is_put_right():
    with World(results_repo=TARGET) as w:
        page_repo(w)
        one_week_later(w)
        real, WEEKLY.pulls.open_pr = WEEKLY.pulls.open_pr, lambda *a: 1 / 0
        try:
            assert len(w.tick({"weekly": WEEKLY}).failed) == 1 and results_prs(w) == []
        finally:
            WEEKLY.pulls.open_pr = real
        tick(w)
        assert len(results_prs(w)) == 1


def test_no_page_without_work_without_a_repo_or_with_the_last_one_open():
    with World(results_repo=TARGET) as w:
        page_repo(w)
        WEEKLY._settled.clear()
        ctx = w.ctx()
        ctx.event("factory-site.ticket.77", telemetry.STUCK, "3 h 0 min in Building")
        w.advance(7 * 86400)
        tick(w)
        assert results_prs(w) == []  # nothing moved that week
        w.offset = timedelta(0)
        one_week_later(w)
        w.levels[TARGET] = 0
        w.server.pulls[(TARGET, 90)] = {
            "number": 90,
            "state": "open",
            "merged": False,
            "head": {"ref": WEEKLY.BRANCH + "2026-01-05", "sha": "s"},
        }
        tick(w)
        assert len(results_prs(w)) == 1
        w.server.pulls[(TARGET, 90)]["state"] = "closed"
        tick(w)
        assert len(results_prs(w)) == 2
    with World(results_repo=None) as w:
        page_repo(w)
        one_week_later(w)
        tick(w)
        assert results_prs(w) == []


def test_new_weeks_go_above_the_old():
    one = WEEKLY.add_week(WEEKLY.INTRO, "2026-12-14", "First.\n")
    two = WEEKLY.add_week(one, "2026-12-21", "Second.\n")
    assert two == WEEKLY.INTRO + "\n## Week to 2026-12-21\n\nSecond.\n\n## Week to 2026-12-14\n\nFirst.\n", two


def test_the_week_ends_at_the_digest_time():
    cfg = {"digest_weekday": "monday", "digest_time": "08:00"}
    local = lambda *a: datetime(*a).astimezone()
    for now, end in (((2026, 12, 21, 7, 59), 14), ((2026, 12, 21, 8, 0), 21), ((2026, 12, 27, 23, 0), 21)):
        assert telemetry.week(cfg, local(*now)) == (local(2026, 12, end - 7, 8), local(2026, 12, end, 8)), now


def test_job_type_and_pr_are_written_down_once():
    with World(results_repo=None) as w:
        item = one_week_later(w)
        w.server.fail_next(9, 500)  # GitHub down: nothing is written, nothing breaks, and the next tick tries again
        tick(w)
        assert not [x for x in w.events() if x["what"] in (telemetry.JOB_TYPE, telemetry.PR)]
        w.server.scripted.clear()
        for _ in range(2):
            tick(w)
        got = [(x["item"], x["what"], x["why"]) for x in w.events() if x["what"] in (telemetry.JOB_TYPE, telemetry.PR)]
        assert got == [(item, "job-type", "Fix"), (item, "merged-pr", f"{TARGET}#1 Report the line number")], got


def test_stuck_is_reported_once_per_stay_at_the_threshold():
    stuck = lambda w: [x for x in w.events() if x["what"] == telemetry.STUCK]
    with World(stuck_seconds=7200, results_repo=None) as w:
        w.runner.hold = True
        item, waiting = w.put(STATE.READY), w.put(STATE.BLOCKED)
        for _ in range(2):
            w.tick(STAGES)
        assert w.status(item) == STATE.BUILDING
        w.advance(7100)
        tick(w)
        assert stuck(w) == []
        w.advance(100)
        for _ in range(3):
            tick(w)
        assert [(x["item"], x["why"], x["to"]) for x in stuck(w)] == [(item, "2 h 0 min in Building", "")], stuck(w)
        assert w.status(item) == STATE.BUILDING and w.status(waiting) == STATE.BLOCKED  # told, not moved
        w.runner.hold = False
        w.tick(STAGES)
        assert w.status(item) == STATE.CHECKING
        w.offset = timedelta(0)  # events carry the real time, so the new stay starts now
        tick(w)
        assert len(stuck(w)) == 1
    with World(stuck_seconds=None, results_repo=None) as w:
        w.put(STATE.BUILDING, Since="2026-01-01")
        tick(w)
        assert stuck(w) == []


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as ex:  # noqa: BLE001
                bad += 1
                print(f"FAIL {name}: {type(ex).__name__}: {ex}")
    sys.exit(1 if bad else 0)
