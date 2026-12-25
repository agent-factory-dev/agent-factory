"""`factory board build` against the fake GitHub. Run: `tests/run-all.sh --noclaude v1_board_fields`."""

import io
import json
import sys
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import board_fields, ontology
from github import fields, hierarchy, issues, projects
from github.core import GHError
from github.owner import OwnerCore
from setup.boardbuild import fields as board
from setup.cmd import board as cmd
from tests.factory.fakegh import core as fake

REPO = "lab/factory-site"


def setup():
    c, server, _, _ = fake.make_core(min_mutation_spacing_s=0)
    return c, server


def factory(c, *args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stderr(err):
        code = cmd.run(["build", "lab", *args], core=c, out=out)
    return code, out.getvalue().partition("by hand")[0], err.getvalue()  # the steps by hand are test_board_views.py's


def live(c):
    """What the board looks like now: (Status options, project field types, issue fields {name: options in order}, type names)."""
    pid = next(p["id"] for p in projects.list_projects(c, "lab") if p["title"] == board_fields.spec()["title"])
    pf = {f["name"]: f for f in fields.list_project_fields(c, pid)}
    ifs = {f["name"]: [o["name"] for o in fields.ordered(f["options"])] for f in fields.list_issue_fields(c, "lab")}
    return pid, pf, ifs, [t["name"] for t in hierarchy.list_types(c, "lab")]


def test_bare_org_gets_the_full_setup_then_no_changes():
    c, server = setup()
    code, out, _ = factory(c)
    assert code == 0 and "done: create project Factory Site" in out
    _, pf, ifs, types = live(c)
    assert [o["name"] for o in pf["Status"]["options"]] == list(ontology.default().states)
    kinds = {n: pf[n]["dataType"] for n in ("Since", "Rounds", "Code status", "Worker", "Target repo")}
    assert kinds == {"Since": "DATE", "Rounds": "NUMBER", "Code status": "TEXT", "Worker": "TEXT", "Target repo": "TEXT"}
    assert ifs == {
        "Priority": ["p0", "p1", "p2", "p3"],
        "Size": ["S", "M", "L"],
        "Block reason": ["needs-access", "needs-decision", "keeps-failing", "outside-down"],
        "Source": ["you", "agent-in-work", "research-factory"],
        "Impact": [],
        "Confidence": ["low", "medium", "high"],
        "Value": [],
    }
    assert set(ifs) <= set(pf)  # every issue field is on the project too
    assert types == ["Dump", "Idea", "Research", "Bug", "Feature"]  # Fix is GitHub's Bug
    before = json.dumps([server.projects, server.issue_fields, server.issue_types])
    assert factory(c)[:2] == (0, "no changes\n")
    assert json.dumps([server.projects, server.issue_fields, server.issue_types]) == before


def test_dry_run_prints_the_whole_plan_and_writes_nothing():
    c, server = setup()
    code, plan, _ = factory(c, "--dry-run")
    assert code == 0 and not server.projects and not server.issue_fields.get("lab") and not server.issue_types.get("lab")
    done = factory(c)[1]
    assert plan.replace("would ", "") == done.replace("done: ", "")  # the plan is exactly what apply then does
    assert factory(c, "--dry-run")[1] == "no changes\n"


def test_github_defaults_are_renamed_or_left_alone_never_deleted():
    c, server = setup()
    for name in ("Task", "Bug"):
        hierarchy.ensure_type(c, "lab", name, "a default")
    server.issue_types["lab"][1]["is_enabled"] = False
    prio = fields.create_issue_field(c, "lab", "Priority", "single_select", ["Urgent", "High", "Medium", "Low"])
    ids = {o["name"]: o["id"] for o in prio["options"]}
    fields.create_issue_field(c, "lab", "Start date", "date")
    out = factory(c)[1]
    assert "Priority options: Urgent, High, Medium, Low -> p0, p1, p2, p3" in out and "update issue type Bug" in out
    now = next(f for f in fields.list_issue_fields(c, "lab") if f["name"] == "Priority")
    assert {o["name"]: o["id"] for o in now["options"]} == {
        "p0": ids["Urgent"], "p1": ids["High"], "p2": ids["Medium"], "p3": ids["Low"],
    }  # fmt: skip
    types = {t["name"]: t for t in hierarchy.list_types(c, "lab")}
    assert types["Task"]["description"] == "a default" and types["Bug"]["is_enabled"]
    assert "Start date" in live(c)[2] and factory(c)[1] == "no changes\n"


def test_an_added_option_keeps_the_values_items_already_have():
    c, _ = setup()
    want = board_fields.spec()
    status, options = want["status"]
    board.build(c, "lab", True, {**want, "status": (status, options[1:])})
    pid, pf, _, _ = live(c)
    item = projects.add_item(c, pid, issues.create(c, REPO, "t", "b")["node_id"])
    fields.set_item_value(c, pid, item, pf[status], options[2])
    f = next(f for f in fields.list_issue_fields(c, "lab") if f["name"] == "Size")
    fields.set_issue_field_options(c, "lab", f, ["XXL", "S", "M", "L"])  # someone added one, first
    assert board.build(c, "lab", True) == [
        "update issue field Size options: XXL, S, M, L -> S, M, L, XXL",
        f"set {status} options: {', '.join(options)}",
    ]
    assert projects.items(c, pid)[0]["values"][status] == options[2]
    assert board.build(c, "lab", True) == []


def test_a_status_option_that_holds_items_is_not_removed():
    c, _ = setup()
    factory(c)
    pid, pf, _, _ = live(c)
    names = [o["name"] for o in pf["Status"]["options"]]
    status = fields.set_options(c, pid, pf["Status"]["id"], [*names, "Someday", "Unused"])
    item = projects.add_item(c, pid, issues.create(c, REPO, "t", "b")["node_id"])
    fields.set_item_value(c, pid, item, status, "Someday")
    code, _, err = factory(c)
    assert code == 1 and "Someday" in err and "Unused" not in err
    assert projects.items(c, pid)[0]["values"]["Status"] == "Someday"
    fields.set_item_value(c, pid, item, status, "Inbox")
    assert factory(c)[0] == 0 and projects.items(c, pid)[0]["values"]["Status"] == "Inbox"


def test_a_build_that_stops_shows_what_it_did_and_a_rerun_finishes():
    c, server = setup()
    c.cfg["retries"] = 0
    real = server.graphql_handlers[:]
    server.graphql_handlers[:] = [h for h in real if h[0] != "CreateField"]
    code, out, err = factory(c)
    assert code == 1 and "done: create project Factory Site" in out and "Since" not in out and err
    server.graphql_handlers[:] = real
    code, out, _ = factory(c)
    assert code == 0 and out.startswith("done: create project field Since") and factory(c)[1] == "no changes\n"


def test_a_field_of_the_wrong_type_fails_loudly():
    c, _ = setup()
    fields.create_issue_field(c, "lab", "Impact", "text")
    code, _, err = factory(c)
    assert code == 1 and "Impact" in err and "number" in err


def test_a_project_field_hiding_an_issue_field_fails_loudly():
    c, _ = setup()
    p = projects.create(c, "lab", board_fields.spec()["title"])
    fields.create_project_field(c, p["id"], "Impact", "NUMBER")
    code, _, err = factory(c)
    assert code == 1 and "its own field 'Impact'" in err


def test_a_project_of_somebody_else_is_refused_before_any_change():
    c, server = setup()
    pid = projects.create(c, "lab", board_fields.spec()["title"])["id"]
    projects.add_item(c, pid, issues.create(c, REPO, "t", "b")["node_id"])
    before = json.dumps([server.projects, server.issue_fields, server.issue_types])
    for args in ((), ("--dry-run",)):
        code, out, err = factory(c, *args)
        assert code == 1 and not out and "was not made by the factory" in err and "rename" in err
    assert json.dumps([server.projects, server.issue_fields, server.issue_types]) == before
    server.projects[pid]["title"] = "Theirs"
    assert factory(c)[0] == 0 and len(server.projects) == 2  # renamed: the factory makes its own
    own = live(c)[0]
    projects.add_item(c, own, issues.create(c, REPO, "t2", "b")["node_id"])
    assert factory(c)[:2] == (0, "no changes\n")  # its own board may hold items


def test_a_closed_project_is_skipped_for_an_open_one_and_refused_alone():
    c, server = setup()
    title = board_fields.spec()["title"]
    server.projects[projects.create(c, "lab", title)["id"]]["closed"] = True
    code, _, err = factory(c)
    assert code == 1 and "closed" in err
    projects.create(c, "lab", title)
    assert factory(c)[0] == 0 and len(server.projects) == 2


def test_owner_core_goes_through_gh_and_reports_errors():
    calls = []

    def gh(args, stdin):
        calls.append((args, stdin and json.loads(stdin)))
        if args[:2] == ["-X", "PUT"]:
            return 1, '{"message":"Not Found"}', "gh: Not Found (HTTP 404)"
        return 0, json.dumps({"data": {"ok": 1}} if args[0] == "graphql" else [{"id": 1}]), ""

    c = OwnerCore(run=gh)
    assert c.rest("GET", "/orgs/lab/issue-types") == [{"id": 1}] and c.graphql("query X", {"a": 1}) == {"ok": 1}
    assert calls == [
        (["-X", "GET", "orgs/lab/issue-types"], None),
        (["graphql", "--input", "-"], {"query": "query X", "variables": {"a": 1}}),
    ]
    try:
        c.rest("PUT", "/orgs/lab/issue-types/1", {"name": "x"})
    except GHError as e:
        assert e.status == 404
    else:
        raise AssertionError("a failed gh call did not raise")


def test_owner_core_reads_again_after_a_fault_of_github_but_never_writes_again():
    wrong = "gh: Something went wrong while executing your query on 2026-01-01T00:00:00Z. Please include `x` when reporting this issue."
    for err in (wrong, "gh: HTTP 502", "gh: Bad Gateway (HTTP 502)"):
        for do, tries in (
            (lambda c: c.graphql("query X"), 2),
            (lambda c: c.rest("GET", "/x"), 2),
            (lambda c: c.graphql("mutation X"), 1),
            (lambda c: c.rest("POST", "/x", {}), 1),
        ):
            calls, slept = [], []

            def gh(args, stdin, calls=calls, err=err):
                calls.append(args)
                return (1, "", err) if len(calls) == 1 else (0, '{"data": {}}', "")

            try:
                do(OwnerCore(run=gh, sleep=slept.append))
            except GHError:
                assert tries == 1
            assert (len(calls), len(slept)) == (tries, tries - 1), (err, tries, calls)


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
