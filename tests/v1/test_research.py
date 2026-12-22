"""A Research ticket through the real stages, with a stand-in for its session. Git is real: a local folder plays GitHub's code.
Run: `tests/run-all.sh --noclaude v1_research`."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from lib.v1.control import contracts, pipeline
from lib.v1.control.contracts import BLOCK_REASON, JOB, REASON, SOURCE, SOURCE_FIELD, STATE
from lib.v1.delivery import session
from lib.v1.delivery.stages import _research
from lib.v1.github import hierarchy
from lib.v1.ideas import filing
from tests.v1.fakegh import changes
from tests.v1.fakegh.hierarchy import page
from tests.v1.stubs import GOOD, TARGET, WORK, StubRunner, World, answer, failed_check, failure

FOUND = {name: mod for name, mod in pipeline.discover().items() if name in ("claim", "build", "check", "ci", "merge", "dropfolder")}
FINDINGS = "docs/research/1-line-numbers.md"


def git(folder, *args):
    who = {f"GIT_{who}_{key}": "a@b" for who in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")}
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **who}
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Researcher(StubRunner):
    """The stub runner, whose researcher sessions also commit `writes` and leave origin.git as lib/v1/delivery/session.py does."""

    def __init__(self, bare, pulls):
        super().__init__(pulls)
        self.bare, self.writes, self.link = bare, [FINDINGS], None  # link: FINDINGS is a link to it

    def start(self, ctx, role, prompt, workdir, inputs):
        new = str(workdir) not in self.sessions
        handle = super().start(ctx, role, prompt, workdir, inputs)
        if new and role == _research.ROLE:
            origin, clone = workdir / "origin.git", workdir / "clone"
            workdir.mkdir(parents=True)
            git(workdir, "clone", "-q", "--bare", str(self.bare), str(origin))
            git(workdir, "clone", "-q", str(origin), str(clone))
            if inputs["branch"] in git(origin, "branch", "--format=%(refname:short)").split():
                git(clone, "checkout", "-q", inputs["branch"])
            for name in self.writes:
                (clone / name).parent.mkdir(parents=True, exist_ok=True)
                (clone / name).write_text(f"found by {workdir.name}\n", encoding="utf-8")
            if self.link:
                (clone / FINDINGS).parent.mkdir(parents=True)
                (clone / FINDINGS).symlink_to(self.link)
            git(clone, "add", "-A")
            git(clone, "commit", "-q", "--allow-empty", "-m", "findings")
            git(clone, "push", "-q", "origin", f"HEAD:{session.RESULT_REF}")
            self.sessions[str(workdir)]["result"].bundle = workdir / "result.bundle"
        return handle

    def prompts(self, role):
        return [s["prompt"] for s in self.sessions.values() if s["handle"]["role"] == role]


class Site(World):
    def __enter__(self):
        super().__enter__()
        home = Path(self._tmp.name)
        self.bare, src = home / "github" / f"{TARGET}.git", home / "src"
        for folder in (self.bare, src):
            folder.mkdir(parents=True)
        git(self.bare, "init", "-q", "--bare", "-b", "main")
        git(src, "init", "-q", "-b", "main")
        (src / "README.md").write_text("start\n", encoding="utf-8")
        git(src, "add", "-A")
        git(src, "commit", "-q", "-m", "start")
        git(src, "push", "-q", str(self.bare), "main")
        self.core.cfg["git_url"] = f"file://{home}/github"
        self.runner = Researcher(self.bare, self.server.pulls)
        changes.install(self.server, TARGET)
        self.server.route(
            "GET", f"/repos/{WORK}/issues", lambda srv, m, body, query, headers: (200, page(list(srv.issues.values()), query))
        )
        return self

    def changed(self, branch):
        return git(self.bare, "diff", "--name-only", f"main...{branch}").split()

    def until(self, item, *ends):
        """Tick until the item is in one of these states; CI is green as soon as it runs. Returns the states it went through."""
        path = [self.status(item)]
        for _ in range(20):
            if path[-1] in ends:
                return path
            if path[-1] == STATE.CI:
                self.server.pr.files = [{"filename": f} for f in self.changed(self.claim(item)["branch"])]
                self.checks(item, "success")
            report = self.tick(FOUND)
            assert not report.failed, report.failed
            if self.status(item) != path[-1]:
                path.append(self.status(item))
        raise AssertionError(f"still not in {ends}: {path}")

    def ideas(self, item):
        """The Ideas filed under the item: [(title, Status, Source)]."""
        rows = hierarchy.sub_issues(self.core, WORK, contracts.key(item)[1])
        have = [(r["title"], self.fields(f"work.idea.{r['number']}")) for r in rows]
        return [(title, f["Status"], f[SOURCE_FIELD]) for title, f in have]


IDEA = (GOOD["idea"]["title"], STATE.INBOX, SOURCE.RESEARCH_FACTORY)


def test_a_research_ticket_ends_with_a_merged_findings_pr_and_an_idea():
    with Site() as w:
        item = w.put(STATE.READY, JOB.RESEARCH)
        path = w.until(item, STATE.DONE)
        assert path == [STATE.READY, STATE.TAKEN, STATE.BUILDING, STATE.CHECKING, STATE.CI, STATE.MERGING, STATE.DONE], path
        assert [role for role, _ in w.runner.started] == ["researcher", "checker"]
        (_, pr), ticket = next(iter(w.server.pulls.items())), w.server.issues[(WORK, 1)]
        assert pr["merged"] and contracts.check_pr_body(pr["body"]) == f"{WORK}#1" and w.changed(pr["head"]["ref"]) == [FINDINGS]
        assert (ticket["state"], ticket["state_reason"]) == ("closed", "completed")
        assert w.ideas(item) == [IDEA]
        assert "docs/research/1-<short-name>.md" in w.runner.prompts("researcher")[0]
        assert "claims have sources" in w.runner.prompts("checker")[0]


def test_a_second_session_files_no_follow_up_twice():
    with Site() as w:
        item = w.put(STATE.READY, JOB.RESEARCH)
        again = [GOOD["idea"], {**GOOD["idea"], "title": "Check anchors"}]  # it repeats one all the same
        w.runner.script("researcher", answer("researcher"), answer("researcher", follow_ups=again))
        w.runner.script("checker", failed_check("A claim has no source."))
        w.until(item, STATE.DONE)
        first, second = w.runner.prompts("researcher")
        assert IDEA[0] not in first and f"leave them out of yours:\n- {IDEA[0]}" in second and "- A claim has no source." in second
        assert len(w.server.pulls) == 1 and w.ideas(item) == [IDEA, ("Check anchors", *IDEA[1:])]


def test_a_change_to_another_file_blocks():
    other = ["src/a.py", "docs/research.md", "docs/research/2-other.md", "docs/research/tool.py", "docs/research/1-x/notes.md"]
    with Site() as w:
        item = w.put(STATE.READY, JOB.RESEARCH)
        w.runner.writes = [FINDINGS, *other]
        w.until(item, STATE.CHECKING, STATE.BLOCKED)
        assert (w.status(item), w.fields(item)[BLOCK_REASON]) == (STATE.BLOCKED, REASON.KEEPS_FAILING)
        why = w.events()[-1]["why"]
        assert all(f"{path!a}" in why for path in other) and FINDINGS not in why, why
        assert not w.server.pulls and git(w.bare, "branch", "--format=%(refname:short)") == "main"


def test_a_ticket_whose_follow_ups_are_half_filed_files_them_all():
    ideas = [GOOD["idea"], {**GOOD["idea"], "title": "Check anchors"}]
    with Site() as w:
        item, ctx = w.put(STATE.BUILDING, JOB.RESEARCH), w.ctx()
        filing._open(ctx, JOB.IDEA, filing._idea_text(ideas[0], filing._mark("r1-researcher-0", 1)))
        hierarchy.add_sub_issue(ctx.core, WORK, 1, w.server.issues[(WORK, 2)]["id"])
        assert _research.new_ideas(ctx, item, "r1-researcher-0", ideas) == ideas
        assert _research.new_ideas(ctx, item, "r1-researcher-1", ideas) == ideas[1:]


def test_a_change_without_a_real_findings_file_blocks():
    for link, why in ((None, "no file with the findings"), ("../../README.md", "it must be an ordinary file")):
        with Site() as w:
            item = w.put(STATE.READY, JOB.RESEARCH)
            w.runner.writes, w.runner.link = [], link
            w.until(item, STATE.CHECKING, STATE.BLOCKED)
            assert (w.status(item), w.fields(item)[BLOCK_REASON]) == (STATE.BLOCKED, REASON.KEEPS_FAILING)
            assert why in w.events()[-1]["why"] and not w.server.pulls, w.events()[-1]["why"]


def test_a_changed_issue_type_counts_from_the_next_session():
    with Site() as w:
        item = w.put(STATE.READY, JOB.RESEARCH)
        w.runner.hold = True
        w.until(item, STATE.BUILDING)
        w.server.issues[(WORK, 1)]["type"] = {"name": "Feature"}
        w.tick(FOUND)
        assert len(w.runner.started) == 1
        w.runner.hold = False
        w.until(item, STATE.CHECKING)
        assert [role for role, _ in w.runner.started] == ["researcher"]
    with Site() as w:
        item = w.put(STATE.READY, JOB.RESEARCH)
        w.runner.script("researcher", failure("bad-result"))
        w.until(item, STATE.BUILDING)
        w.server.issues[(WORK, 1)]["type"] = {"name": "Feature"}
        w.tick(FOUND)
        w.tick(FOUND)
        assert [role for role, _ in w.runner.started] == ["researcher", "builder"]


def test_the_brief_fits_the_contract():
    brief = (ROOT / "agents" / "v1" / f"{_research.ROLE}.md").read_text(encoding="utf-8")
    contracts.validate("builder-result", session.last_json(brief.partition("```json")[2]))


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
