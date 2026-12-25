"""`factory ticket file`: a hand-written ticket into Ready, on the fake GitHub. Run: `tests/run-all.sh --noclaude v1_ticket`."""

import base64
import io
import sys
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
import github
from control import board_fields, pipeline, site
from control.contracts import PRIORITY, SIZE, SOURCE, SOURCE_FIELD, STATE, TARGET_REPO
from delivery.cmd import ticket as cmd
from github import projects
from github.core import GHError
from tests.factory.stubs import ORG, STAGES, TARGET, TEMPLATE, WORK, World
from tests.factory.test_filing import built

BODY = """### Problem

No line number.

### How to reproduce

Run `linkcheck README.md`.

### Done when

- [ ] The output names the line (verify: test: tests/test_lines.py)
"""
ARGS = ["--title", "Report the line", "--type", "Fix", "--priority", "p1", "--size", "S"]


def site_with(w, *repos):
    """The site config on GitHub: the template, with refinement off and these repos enabled."""
    text = TEMPLATE.read_text().replace("refinement: on ", "refinement: off")
    text = text.replace("enabled_repos:\n  - example-org/demo-repo", "enabled_repos:\n" + "\n".join(f"  - {r}" for r in repos))
    content = base64.b64encode(text.encode()).decode()
    w.server.route("GET", f"/repos/{WORK}/contents/factory/config.yaml", lambda *_: (200, {"content": content}))


def run(w, *args, body=BODY, core=True):
    """(exit code, what it printed, what it said on stderr)"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stderr(err):
        code = cmd.run(["file", ORG, *args], core=w.core if core else None, out=out, stdin=io.StringIO(body))
    return code, out.getvalue().strip(), err.getvalue()


def test_a_hand_written_ticket_goes_through_the_gate_to_ready_and_on_to_done():
    with World(refinement="off") as w:
        built(w)
        site_with(w, TARGET)
        assert run(w, *ARGS) == (0, "factory-site.ticket.1", "")
        issue, got = w.server.issues[(WORK, 1)], w.fields("factory-site.ticket.1")
        assert (issue["title"], issue["body"], issue["type"]["name"]) == ("Report the line", BODY, "Bug")
        assert (got["Status"], got["Code status"], got[SOURCE_FIELD]) == (STATE.READY, STATE.READY, SOURCE.YOU)
        assert (got[PRIORITY], got[SIZE], got[TARGET_REPO]) == ("p1", "S", TARGET)
        assert [(e["what"], e["from"], e["to"]) for e in w.events()] == [("16", "New", STATE.READY)]
        # and the line takes it from there, with the real triage and shaping switched off
        project = next(p for p in projects.list_projects(w.core, ORG) if p["title"] == board_fields.spec()["title"])
        w.gh.items["factory-site.ticket.1"] = next(c["values"] for c in projects.items(w.core, project["id"]) if c["issue"]["number"] == 1)
        github.use(w.gh)
        found = {**STAGES, **{k: v for k, v in pipeline.discover().items() if k in ("triage", "shaping")}}
        for _ in range(12):
            assert w.tick(found).failed == []
            if w.status("factory-site.ticket.1") == STATE.CI:
                w.checks("factory-site.ticket.1", "success")
        assert w.status("factory-site.ticket.1") == STATE.DONE and issue["state_reason"] == "completed"


def test_what_the_gate_refuses_is_not_filed():
    with World() as w:
        built(w)
        site_with(w, TARGET)
        for body, args, why in (
            (BODY.replace(" (verify: test: tests/test_lines.py)", ""), ARGS, "does not say how it is verified"),
            (BODY.replace("### Problem", "### Trouble"), ARGS, "section 'Problem' is missing or empty"),
            ("", ARGS, "section 'Done when' has no lines"),
            (BODY, [*ARGS, "--target-repo", "lab/other"], "does not work on lab/other"),
            (BODY, ["--title", " ", *ARGS[2:]], "needs a title"),
        ):
            code, out, err = run(w, *args, body=body)
            assert code == 1 and out == "" and why in err, err
        assert w.server.issues == {} and w.events() == []


def test_the_target_repo_must_be_named_when_there_are_two():
    with World() as w:
        built(w)
        site_with(w, TARGET, "lab/two")
        code, _, err = run(w, *ARGS)
        assert code == 1 and "Target repo is not set" in err and w.server.issues == {}
        assert run(w, *ARGS, "--target-repo", "lab/two")[0] == 0 and w.fields("factory-site.ticket.1")[TARGET_REPO] == "lab/two"


def test_a_failure_half_way_names_the_issue_and_leaves_no_status():
    with World() as w:  # no board: nothing is opened
        site_with(w, TARGET)
        code, _, err = run(w, *ARGS)
        assert code == 1 and "no open project" in err and "opened" not in err and w.events() == []
    with World() as w:
        built(w)
        site_with(w, TARGET)
        real = w.core.graphql

        def graphql(query, variables=None):
            if query.startswith("mutation"):
                raise GHError(502, "down")
            return real(query, variables)

        w.core.graphql = graphql
        code, _, err = run(w, *ARGS)
        assert code == 1 and "down" in err and f"https://github.com/{WORK}/issues/1" in err and w.events() == []


def test_it_signs_in_as_the_factory():
    with World() as w:
        built(w)
        site_with(w, TARGET)
        asked, real = [], site.Site
        site.Site = lambda org: SimpleNamespace(core=lambda: asked.append(org) or w.core)
        try:
            assert run(w, *ARGS, core=False)[0] == 0 and asked == [ORG]
        finally:
            site.Site = real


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
