"""v1 GitHub projects, fields, views, types, sub-issues and dependencies, all against the fake. Run: `tests/run-all.sh --noclaude v1_gh_projects`."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1.github import core as ghcore
from lib.v1.github import fields, hierarchy, issues, projects
from tests.v1.fakegh import core as fake

REPO = "lab/work"


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"{getattr(fn, '__name__', fn)} did not raise {exc.__name__}")


def setup():
    c, server, _, _ = fake.make_core(min_mutation_spacing_s=0)
    return c, server, projects.create(c, "lab", "Factory")


def test_projects_create_find_and_unknown_org():
    c, server, p = setup()
    assert p["title"] == "Factory" and p["number"] == 1 and p["id"] in server.projects
    assert projects.find(c, "lab", "Factory")["id"] == p["id"] and projects.find(c, "lab", "Nope") is None
    assert projects.create(c, "lab", "Second")["number"] == 2
    e = raises(ghcore.GHError, projects.create, c, "ghost", "x")
    assert "ghost" in str(e)


def test_items_added_once_and_listed_with_paging():
    c, server, p = setup()
    server.page_size = 2
    nodes = [issues.create(c, REPO, f"t{i}", "b")["node_id"] for i in range(5)]
    ids = [projects.add_item(c, p["id"], n) for n in nodes]
    assert len(set(ids)) == 5 and projects.add_item(c, p["id"], nodes[0]) == ids[0]  # again: same item
    got = projects.items(c, p["id"])
    assert [i["id"] for i in got] == ids and [i["issue"]["number"] for i in got] == [1, 2, 3, 4, 5]
    assert got[0]["issue"]["repo"] == REPO
    raises(ghcore.GHError, projects.add_item, c, p["id"], "I_nope")


def test_project_fields_keep_values_of_every_type():
    c, _, p = setup()
    status = next(f for f in fields.list_project_fields(c, p["id"]) if f["name"] == "Status")  # every new project has one
    assert [o["name"] for o in status["options"]] == ["Todo", "In Progress", "Done"]
    status = fields.set_options(c, p["id"], status["id"], ["Inbox", "Ready"])
    fields.create_project_field(c, p["id"], "Rounds", "NUMBER")
    fields.create_project_field(c, p["id"], "Since", "DATE")
    fields.create_project_field(c, p["id"], "Worker", "TEXT")
    assert [o["name"] for o in status["options"]] == ["Inbox", "Ready"]
    item = projects.add_item(c, p["id"], issues.create(c, REPO, "t", "b")["node_id"])
    by_name = {f["name"]: f for f in fields.list_project_fields(c, p["id"])}
    assert set(by_name) == {"Status", "Rounds", "Since", "Worker"}
    fields.set_item_value(c, p["id"], item, by_name["Status"], "Ready")
    fields.set_item_value(c, p["id"], item, by_name["Rounds"], 2)
    fields.set_item_value(c, p["id"], item, by_name["Since"], "2026-12-21")
    fields.set_item_value(c, p["id"], item, by_name["Worker"], "factory-bot")
    assert projects.items(c, p["id"])[0]["values"] == {"Status": "Ready", "Rounds": 2, "Since": "2026-12-21", "Worker": "factory-bot"}
    fields.set_item_value(c, p["id"], item, by_name["Status"], "Inbox")  # overwrites
    assert projects.items(c, p["id"])[0]["values"]["Status"] == "Inbox"
    raises(ValueError, fields.set_item_value, c, p["id"], item, by_name["Status"], "Nowhere")
    raises(ghcore.GHError, fields.set_item_value, c, p["id"], item, by_name["Since"], "21/12/2026")
    raises(ghcore.GHError, fields.create_project_field, c, p["id"], "status", "TEXT")  # names are unique, any case
    raises(ValueError, fields.create_project_field, c, p["id"], "X", "BOOLEAN")
    raises(ValueError, fields.create_project_field, c, p["id"], "X", "TEXT", ["a"])


def test_add_options_keeps_existing_options_and_item_values():
    c, server, p = setup()
    status = fields.create_project_field(c, p["id"], "Stage", "SINGLE_SELECT", ["Inbox"])
    item = projects.add_item(c, p["id"], issues.create(c, REPO, "t", "b")["node_id"])
    fields.set_item_value(c, p["id"], item, status, "Inbox")
    after = fields.add_options(c, p["id"], status["id"], ["Ready", "Inbox", "Ready", "Done"])
    assert [o["name"] for o in after["options"]] == ["Inbox", "Ready", "Done"]
    assert after["options"][0]["id"] == status["options"][0]["id"]
    assert projects.items(c, p["id"])[0]["values"]["Stage"] == "Inbox"
    n = len(server.requests)
    fields.add_options(c, p["id"], status["id"], ["Done"])  # nothing new: no write
    assert len(server.requests) == n + 2  # two reads (one per call into the field list), no update
    text = fields.create_project_field(c, p["id"], "Worker", "TEXT")
    raises(ValueError, fields.add_options, c, p["id"], text["id"], ["x"])


def test_set_options_replaces_the_list_and_paging_covers_lists():
    c, server, p = setup()
    status = next(f for f in fields.list_project_fields(c, p["id"]) if f["name"] == "Status")
    done = next(o for o in status["options"] if o["name"] == "Done")
    after = fields.set_options(c, p["id"], status["id"], ["Ready", "Done"])
    assert [o["name"] for o in after["options"]] == ["Ready", "Done"] and after["options"][1]["id"] == done["id"]
    server.page_size = 2
    for i in range(4):
        projects.create(c, "lab", f"P{i}")
    assert [x["title"] for x in projects.list_projects(c, "lab")] == ["Factory", "P0", "P1", "P2", "P3"]
    parent = issues.create(c, REPO, "p", "b")
    kids = [issues.create(c, REPO, f"k{i}", "b") for i in range(105)]
    for k in kids:
        hierarchy.add_sub_issue(c, REPO, parent["number"], k["id"])
        hierarchy.add_blocked_by(c, REPO, parent["number"], k["id"])
    assert len(hierarchy.sub_issues(c, REPO, parent["number"])) == 105  # more than one page of 100
    assert len(hierarchy.blocked_by(c, REPO, parent["number"])) == 105


def test_views_are_made_read_back_and_updated():
    c, _, p = setup()
    ids = projects.field_ids(c, "lab", p)
    assert ids["Type"][1] is None and ids["Title"][1]  # GraphQL does not list Type
    view = {
        "layout": "board",
        "filter": "status:Ready",
        "fields": ["Title", "Type"],
        "sort": [("Status", "asc")],
        "group": None,
        "columns": "Status",
    }
    projects.create_view(c, "lab", p, "Factory", view, ids)
    got = projects.views(c, p["id"])
    assert [{k: v[k] for k in view} for v in got] == [{**view, "fields": ["Title"]}] and got[0]["name"] == "Factory"
    projects.update_view(c, got[0]["id"], "table", "status:Done", [ids["Status"][1]])
    now = projects.views(c, p["id"])[0]
    assert (now["layout"], now["filter"], now["fields"], now["sort"]) == ("table", "status:Done", ["Status"], view["sort"])
    projects.update_view(c, got[0]["id"], "board", "status:Ready")  # no fields given: they stay
    assert projects.views(c, p["id"])[0]["fields"] == ["Status"]
    raises(ValueError, projects.create_view, c, "lab", p, "Bad", {**view, "layout": "kanban"}, ids)


def test_issue_fields_keep_values_per_issue():
    c, _, _ = setup()
    prio = fields.create_issue_field(c, "lab", "Priority", "single_select", ["p0", "p1"])
    impact = fields.create_issue_field(c, "lab", "Impact", "number")
    assert [f["name"] for f in fields.list_issue_fields(c, "lab")] == ["Priority", "Impact"]
    a, b = (issues.create(c, REPO, t, "b")["number"] for t in "ab")
    fields.set_issue_field_values(c, REPO, a, {prio["id"]: "p0", impact["id"]: 3})
    fields.set_issue_field_values(c, REPO, a, {prio["id"]: "p1"})  # changes one, keeps the other
    assert fields.by_name(fields.get_issue_field_values(c, REPO, a), [prio, impact]) == {"Priority": "p1", "Impact": 3}
    assert fields.by_name(fields.get_issue_field_values(c, REPO, a), [impact]) == {"Impact": 3}  # Priority is not on the board
    assert fields.get_issue_field_values(c, REPO, b) == []
    assert raises(ghcore.GHError, fields.set_issue_field_values, c, REPO, a, {prio["id"]: "p9"}).status == 422
    assert raises(ghcore.GHError, fields.set_issue_field_values, c, REPO, a, {"IF_none": 1}).status == 422
    assert raises(ghcore.GHError, fields.get_issue_field_values, c, REPO, 99).status == 404


def test_issue_types_ensure_is_idempotent_and_capped_at_25():
    c, _, _ = setup()
    bug = hierarchy.ensure_type(c, "lab", "Bug")
    assert hierarchy.ensure_type(c, "lab", "Bug")["id"] == bug["id"] and len(hierarchy.list_types(c, "lab")) == 1
    for i in range(24):
        hierarchy.ensure_type(c, "lab", f"Type{i}")
    assert len(hierarchy.list_types(c, "lab")) == hierarchy.MAX_ISSUE_TYPES
    assert raises(ghcore.GHError, hierarchy.ensure_type, c, "lab", "One too many").status == 422
    assert hierarchy.list_types(c, "other") == []


def test_sub_issues_link_list_and_unlink():
    c, _, _ = setup()
    parent, a, b = (issues.create(c, REPO, t, "b") for t in "pab")
    hierarchy.add_sub_issue(c, REPO, parent["number"], a["id"])
    hierarchy.add_sub_issue(c, REPO, parent["number"], b["id"])
    assert [i["number"] for i in hierarchy.sub_issues(c, REPO, parent["number"])] == [2, 3]
    assert raises(ghcore.GHError, hierarchy.add_sub_issue, c, REPO, parent["number"], a["id"]).status == 422
    other = issues.create(c, REPO, "o", "b")
    assert raises(ghcore.GHError, hierarchy.add_sub_issue, c, REPO, other["number"], a["id"]).status == 422  # one parent only
    assert raises(ghcore.GHError, hierarchy.add_sub_issue, c, REPO, parent["number"], 424242).status == 404
    hierarchy.remove_sub_issue(c, REPO, parent["number"], a["id"])
    assert [i["number"] for i in hierarchy.sub_issues(c, REPO, parent["number"])] == [3]
    assert raises(ghcore.GHError, hierarchy.remove_sub_issue, c, REPO, parent["number"], a["id"]).status == 404


def test_blocked_by_dependencies_both_directions():
    c, _, _ = setup()
    a, b, d = (issues.create(c, REPO, t, "b") for t in "abd")
    hierarchy.add_blocked_by(c, REPO, a["number"], b["id"])
    hierarchy.add_blocked_by(c, REPO, a["number"], d["id"])
    assert [i["number"] for i in hierarchy.blocked_by(c, REPO, a["number"])] == [2, 3]
    assert [i["number"] for i in hierarchy.blocking(c, REPO, b["number"])] == [1] and hierarchy.blocking(c, REPO, a["number"]) == []
    assert raises(ghcore.GHError, hierarchy.add_blocked_by, c, REPO, a["number"], b["id"]).status == 422
    assert raises(ghcore.GHError, hierarchy.add_blocked_by, c, REPO, a["number"], a["id"]).status == 422
    hierarchy.remove_blocked_by(c, REPO, a["number"], b["id"])
    assert [i["number"] for i in hierarchy.blocked_by(c, REPO, a["number"])] == [3]
    assert raises(ghcore.GHError, hierarchy.remove_blocked_by, c, REPO, a["number"], b["id"]).status == 404


def test_limits_doc_exists_and_names_each_gap():
    text = (ROOT / "docs/v1/github-limits.md").read_text()
    for word in ("workflow", "view", "issue form", "25", "unproven"):
        assert word.lower() in text.lower(), word
    assert text.count("https://") >= 4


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
