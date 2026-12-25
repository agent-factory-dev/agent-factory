"""Views, issue forms, the form-check workflow and `factory board check`, against the fake GitHub. Run: `tests/run-all.sh --noclaude v1_board_views`."""

import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import contracts, ontology
from github import projects
from setup.boardbuild import forms, views
from setup.cmd import board as cmd
from tests.factory.fakegh import core as fake

NAMES = ["Funnel", "Refine", "Factory", "Waiting on you", "Stuck", "Done this week", "Queue"]
CHECK = ".github/workflows/issue-form-check.yml"


def setup():
    c, server, _, _ = fake.make_core(min_mutation_spacing_s=0, retries=0)
    return c, server


def factory(c, *args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stderr(err):
        code = cmd.run([*args, "lab"], core=c, out=out)
    return code, out.getvalue(), err.getvalue()


def built():
    """A built board whose built-in workflows are off, as after the owner's steps."""
    c, server = setup()
    assert factory(c, "build")[0] == 0
    p = next(iter(server.projects.values()))
    for w in p["workflows"]:
        w["enabled"] = False
    return c, server, p


def test_a_build_makes_every_view_as_written():
    c, _, p = built()
    live = {v["name"]: v for v in p["views"]}
    want = views.spec()
    assert list(live) == list(want) == NAMES
    for name, w in want.items():
        assert set(live[name]["fields"]) == set(w["fields"]), name  # Type too, which GitHub takes but does not report
        assert live[name]["group"] == [w["group"]] * bool(w["group"]), name
    live = {v["name"]: v for v in projects.views(c, p["id"])}
    for name, w in want.items():
        assert {k: live[name][k] for k in ("layout", "filter", "sort", "columns")} == {
            k: w[k] for k in ("layout", "filter", "sort", "columns")
        }, name
    assert live["Waiting on you"]["filter"] == 'status:Blocked,"Your merge",Rethink' and live["Waiting on you"]["group"] == "Block reason"
    assert live["Stuck"]["filter"].endswith(",Merging since:<@today") and live["Queue"]["sort"] == [("Priority", "asc"), ("Since", "asc")]
    assert live["Factory"]["layout"] == "board" and live["Factory"]["columns"] == "Status"


def test_a_mistake_in_the_views_stops_build_and_check_before_any_write():
    good, real = views.FILE.read_text(encoding="utf-8"), views.FILE
    wrong = (
        ("[Ready]", "[Redy]", "'Redy'"),
        ("Value desc", "Value down", "'Value down'"),
        ("Rounds,", "Rnds,", "'Rnds'"),
        ("filter:", "filtr:", "filtr"),
        ("    sort:", "    srt:", "sort, srt"),
        ("board", "bord", "'bord'"),
        ("workflows-allowed:", "workflows-alowed:", "workflows-allowed, workflows-alowed"),
        ("workflows-allowed:", "workflows-allowed:  # ", "workflows-allowed must be a list"),
        ("workflows-allowed: [Auto-add to project, Auto-add sub-issues to project]", "workflows-allowed: Auto-add", "must be a list"),
    )
    with tempfile.TemporaryDirectory() as d:
        views.FILE = Path(d) / "views.yaml"
        try:
            for old, new, says in wrong:
                views.FILE.write_text(
                    good.replace(f"layout: {old}" if old == "board" else old, f"layout: {new}" if old == "board" else new)
                )
                for action in ("build", "check"):
                    c, server = setup()
                    code, _, err = factory(c, action)
                    assert code == 1 and says in err and not server.projects, err
        finally:
            views.FILE = real


def test_check_passes_on_a_built_board_and_writes_nothing():
    c, server, _ = built()
    before = json.dumps([server.projects, server.repos, server.issue_fields, server.issue_types])
    assert factory(c, "check") == (0, "the board matches\n", "")
    assert json.dumps([server.projects, server.repos, server.issue_fields, server.issue_types]) == before
    c, server = setup()
    code, out, _ = factory(c, "check")
    assert code == 1 and "create project Factory Site" in out and "create view Queue" in out and f"write {CHECK}" in out
    assert not server.projects and not server.commits


def test_check_lists_each_difference_and_build_repairs_them():
    c, server, p = built()
    p["views"] = [v for v in p["views"] if v["name"] != "Queue"]
    next(v for v in p["views"] if v["name"] == "Stuck")["filter"] = "status:Done"
    p["views"].append({**p["views"][0], "id": "PVTV_mine", "number": 90, "name": "The owner's own"})
    path = ".github/ISSUE_TEMPLATE/idea.yml"
    server.repos["lab/factory-site"][path] += "# edited\n"
    code, out, _ = factory(c, "check")
    assert code == 1 and out.splitlines() == [
        "differs, build would update view Stuck: filter",
        "differs, build would create view Queue",
        f"differs, build would update {path} in lab/factory-site",
    ]
    assert factory(c, "build")[0] == 0 and factory(c, "check")[0] == 0
    assert "The owner's own" in [v["name"] for v in p["views"]]


def test_a_changed_field_list_is_repaired_or_a_step_by_hand():
    c, _, p = built()
    by_name = {v["name"]: v for v in p["views"]}
    by_name["Refine"]["fields"] = ["Title"]  # shows no Type: the API can repair it
    by_name["Queue"]["fields"] = ["Title", "Type"]  # the API would drop Type
    code, out, _ = factory(c, "check")
    assert code == 1 and "update view Refine: fields" in out and "update view Queue" not in out
    assert "1. In " in out and "(view Queue), set the fields shown to Title, Type, Priority, Size," in out
    factory(c, "build")
    assert "Impact" in by_name["Refine"]["fields"] and by_name["Queue"]["fields"] == ["Title", "Type"]


def test_a_wrong_group_is_seen_even_where_the_right_one_is_not_reported():
    c, _, p = built()
    done = next(v for v in p["views"] if v["name"] == "Done this week")
    done["group"] = ["Status"]
    code, out, _ = factory(c, "check")
    assert code == 1 and "(view Done this week), set Group by to Type," in out


def test_what_the_api_cannot_do_is_a_numbered_list():
    c, server = setup()
    code, out, _ = factory(c, "build")
    steps = out.partition("by hand")[2].splitlines()[1:]
    assert code == 0 and len(steps) == 2 and steps[0].startswith("1. ") and '"Item closed"' in steps[0] and steps[1].startswith("2. ")
    p = next(iter(server.projects.values()))
    p["workflows"] = []
    refine = next(v for v in p["views"] if v["name"] == "Refine")
    refine["group"], refine["sort"] = [], [("Value", "ASC")]
    code, out, _ = factory(c, "check")
    assert code == 1 and "differs" not in out and "matches" not in out
    assert "1. In " in out and "set Sort by to Value (desc)" in out and "2. In " in out and "set Group by to Parent issue" in out
    code, out, _ = factory(c, "build")  # nothing the API can change, so the build says so and repeats the list
    assert code == 0 and out.startswith("no changes\nby hand") and "2. In " in out


def test_forms_come_from_the_job_types_and_land_in_one_commit():
    _, server, _ = built()
    repo = server.repos["lab/factory-site"]
    assert len(server.commits) == 1 and sorted(server.commits[0][2]) == sorted(repo)
    for name, jt in ontology.default().jobtypes.items():
        form = ontology.parse(repo[f".github/ISSUE_TEMPLATE/{name.lower()}.yml"])
        assert (form["name"], form["type"], form["description"]) == (name, jt["github-type"], jt["meaning"])
        assert [b["attributes"]["label"] for b in form["body"]] == jt["required-sections"]
        assert all(b["type"] == "textarea" and b["validations"]["required"] is True for b in form["body"])
        assert len({b["id"] for b in form["body"]}) == len(form["body"])
    assert "@" not in repo[CHECK].replace("@NAME@", "") and "permissions:\n  issues: write\n" in repo[CHECK]


def test_a_missing_work_repo_stops_with_githubs_message():
    c, server = setup()
    del server.repos["lab/factory-site"]
    code, _, err = factory(c, "build")
    assert code == 1 and "lab/factory-site" in err


# ---- the workflow's own script, run as Actions runs it, with a stand-in for gh ----

GH = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[2:]  # after "api"
with open(os.environ["CALLS"], "a") as f:
    f.write(json.dumps(args) + "\\n")
if "--paginate" in args:
    sys.stdout.write(os.environ["COMMENTS"])
"""


def form_check(type_name, body, comments=()):
    """Run it for one issue; returns (its output, the gh calls that write)."""
    text = forms.render()[CHECK]
    env_line = next(line for line in text.splitlines() if line.strip().startswith("FORMS:"))
    script = textwrap.dedent(text.partition("        run: |\n")[2])
    event = {"issue": {"number": 7, "body": body, "type": {"name": type_name}}, "repository": {"full_name": "lab/factory-site"}}
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "gh").write_text(GH)
        (d / "gh").chmod(0o755)
        (d / "event.json").write_text(json.dumps(event))
        env = {
            "PATH": f"{d}:{os.environ['PATH']}",
            "FORMS": json.loads(env_line.partition("FORMS: ")[2]),
            "GITHUB_EVENT_PATH": str(d / "event.json"),
            "CALLS": str(d / "calls"),
            "COMMENTS": "\n".join(map(json.dumps, comments)),
        }
        r = subprocess.run([sys.executable, "-c", script], env=env, check=False, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        calls = [json.loads(x) for x in (d / "calls").read_text().splitlines()] if (d / "calls").exists() else []
    return r.stdout, [a for a in calls if "--paginate" not in a]


def test_the_form_check_names_what_is_missing_once():
    out, calls = form_check("Bug", "### Problem\r\n\r\nIt breaks\r\n\r\n### How to reproduce\r\n\r\n_No response_\r\n")
    assert out == "missing: How to reproduce, Done when\n"
    assert len(calls) == 1 and calls[0][0] == "repos/lab/factory-site/issues/7/comments" and "How to reproduce, Done when" in calls[0][2]
    mine = {"id": 55, "login": "github-actions[bot]", "body": "<!-- issue-form-check -->\nold"}
    copied = {**mine, "id": 54, "login": "someone"}  # another person's comment is never edited
    _, calls = form_check("Bug", None, [copied, mine])
    assert calls[0][:3] == ["-X", "PATCH", "repos/lab/factory-site/issues/comments/55"]
    whole = "## Problem\nx\n## How to reproduce\n### Step 1\nrun it\n## Done when\n- [ ] y"
    assert form_check("Bug", whole) == ("every section is filled in\n", [])
    _, calls = form_check("Bug", whole, [mine])
    assert "is filled in" in calls[0][-1]


def test_what_the_form_check_counts_as_text():
    pasted = "### Raw text\n\n# My idea\n### Part one\nsome words"
    assert form_check("Dump", pasted) == ("every section is filled in\n", [])
    for empty in (
        "",
        "- [ ]",
        "- ",
        "<!-- write\nhere -->",
        "    <!-- write\nhere -->",
        "- [ ] <!-- a --> <!-- b -->",
        "- [ ] <!-- write\nhere -->",
        "* <!-- write\nhere -->",
        "_No response_",
    ):
        body = f"### Problem\nx\n### Done when\n{empty}\n### How to reproduce\ny"
        assert form_check("Bug", body)[0] == "missing: Done when\n", empty
    inline = '### Problem\nA title like "<!--" hides links.\n### How to reproduce\nrun it\n### Done when\n- [ ] y\n\n<!-- shaped -->'
    assert form_check("Bug", inline) == ("every section is filled in\n", [])
    assert contracts.FORM_CHECK in forms.render()[CHECK]  # the shaper and `factory idea show` leave its comment out
    assert form_check("Task", "anything") == ("no form for the issue type Task\n", [])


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
