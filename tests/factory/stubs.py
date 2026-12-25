"""Stubs for building one stage without the others: a runner with scripted results, an item in any state, and samples of all data.

    with World() as w:
        item = w.put(STATE.CHECKING)                       # with the data the build stage would have left
        w.runner.script("checker", failed_check())         # what the next checker session returns (else: a good sample)
        w.tick({"check": check})                           # the real pipeline.tick, a new ctx each time
        assert w.status(item) == STATE.SENT_BACK

`w.ctx()` is a ctx for calling a stage or a contracts function directly. Issues, comments and PRs are in `w.server`
(tests/factory/fakegh); `w.fields(item)` has all fields. `w.advance(seconds)` moves the clock (`asleep=True`: while the Mac sleeps); `w.runner.hold = True` keeps sessions running.
"""

import copy
import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import github
from control import board_fields, config, contracts, events, ontology, pipeline
from control.contracts import (
    CONFIDENCE,
    IMPACT,
    JOB,
    PRIORITY,
    REASON,
    SIZE,
    SOURCE,
    SOURCE_FIELD,
    STATE,
    TARGET_REPO,
    VALUE,
    WORKER,
)
from delivery import runner
from delivery.runner import SessionResult
from github import fields as gh_fields
from github import issues, pulls
from tests.factory import words
from tests.factory.fakegh import FakeGH
from tests.factory.fakegh.core import make_core

TEMPLATE = Path(__file__).resolve().parent.parent.parent / "templates" / "site-config.yaml"
ORG, WORK, TARGET = "lab", "lab/factory-site", "lab/linkcheck"
T0, T1 = "2026-12-21T12:00:00+00:00", "2026-12-21T12:15:00+00:00"

# ---- samples: one good and at least one bad per shape ----

_SESSION = {"role": "builder", "host": "mac", "pid": 123, "workdir": "/tmp/s/r7-1-builder-0", "started_at": T0}
_IDEA = {"title": "Report the line number", "what": "Say which line a broken link is on.", "why": "Long files are hard to search."}
_TICKET = {
    "title": "Report the line number of a broken link",
    "job_type": "Fix",
    "sections": {"Problem": "No line number.", "How to reproduce": "Run linkcheck on README.md."},
    "done_when": [{"line": "The output names the line", "verify": "test: tests/test_lines.py"}],
    "priority": "p2",
    "size": "S",
}


def _case(case, expected, actual):
    return {"case": case, "command": "linkcheck a.md", "expected": expected, "actual": actual, "passed": expected == actual}


GOOD = {
    "claim": {
        "run_id": "r7-1", "worker": "factory", "host": "mac", "claimed_at": T0, "lease_until": T1, "step": "building",
        "branch": "factory/7", "pr": f"{TARGET}#1", "session": _SESSION, "counts": {"auto-clears": 1},
    },
    "session": _SESSION,
    "session-inputs": {"files": {"ticket.md": "the ticket"}, "repo": TARGET, "branch": "factory/7", "seconds": 60},
    "send-back": {"round": 1, "by": "checker", "reasons": ["No test covers the bug."]},
    "split": {"children": [8, 9]},
    "builder-result": {"verdict": "done", "summary": "Added line numbers and a test.", "follow_ups": [_IDEA]},
    "checker-verdict": {
        "verdict": "PASS", "summary": "All met.",
        "lines": [{
            "line": "The output names the line", "met": True, "why": "seen in the output",
            "command": "linkcheck README.md", "result": "README.md:3: a.md",
        }],
        "cases": [_case("An empty file", "nothing", "nothing"), _case("Two links on one line", "both, line 1", "both, line 1")],
        "claims": [{"claim": "Added line numbers.", "holds": True, "why": "seen in the output"}],
    },
    "shaper-result": {"verdict": "shaped", "summary": "A small fix.", "ticket": _TICKET},
    "triage-result": {
        "matches": [{"number": 3, "judgement": "distinct", "why": "Another command."}],
        "impact": 3, "confidence": "medium", "size": "S", "why": "Saves time on every run.",
    },
    "scores": {"impact": 3, "confidence": "medium", "size": None, "duplicates": [8]},
    "idea": _IDEA,
    "drop-file": {"kind": "ideas", "source": "you", "dump": {"title": "Braindump", "text": "line numbers would help"}, "ideas": [_IDEA]},
}  # fmt: skip


def _but(kind, **changes):
    return {**copy.deepcopy(GOOD[kind]), **changes}


BAD = {
    "claim": [_but("claim", lease_until="soon"), _but("claim", pr="7"), _but("claim", run_id=None)],
    "session": [_but("session", pid="123")],
    "session-inputs": [_but("session-inputs", repo="linkcheck")],
    "send-back": [_but("send-back", reasons=[]), _but("send-back", by="somebody")],
    "split": [{"children": []}],
    "builder-result": [
        _but("builder-result", verdict="blocked"),  # no reason
        _but("builder-result", verdict="blocked", block_reason="bored"),
        _but("builder-result", block_reason="needs-access"),
        {"summary": "no verdict"},
        "done",
    ],
    "checker-verdict": [
        _but("checker-verdict", lines=[{"line": "The output names the line", "met": False, "why": "it does not"}]),
        _but("checker-verdict", verdict="FAIL"),  # no reason
        _but("checker-verdict", lines=[]),
        _but("checker-verdict", cases=[_case("An empty file", "nothing", "a traceback")]),  # PASS with a case that failed
        _but("checker-verdict", claims=[{"claim": "It never fails.", "holds": False, "why": "it does"}]),
        _but("checker-verdict", cases=[{"case": "An empty file", "passed": True}]),  # not what was run, nor what came out
    ],
    "shaper-result": [
        _but("shaper-result", verdict="split"),  # no children
        _but("shaper-result", ticket=None),
        _but("shaper-result", ticket={**_TICKET, "priority": "p0"}),
        _but("shaper-result", ticket={**_TICKET, "done_when": []}),
        _but("shaper-result", verdict="split", children=[{**_TICKET, "after": [0]}]),  # waits on itself
    ],
    "triage-result": [_but("triage-result", impact=6), _but("triage-result", matches=[{"number": 3, "judgement": "same", "why": "x"}])],
    "scores": [_but("scores", confidence="sure"), _but("scores", duplicates=["#8"])],
    "idea": [_but("idea", why=" ")],
    "drop-file": [
        _but("drop-file", dump=None),
        _but("drop-file", parent="factory-site.ticket.7"),
        _but("drop-file", source=None),
        {"kind": "rethink", "item": "factory-site.idea.7", "verdict": "shape", "why": "clearer now"},  # no body
    ],
}


def answer(role, **changes):
    """A session that ended well, with the role's good sample (changed)."""
    result = _but(runner.RESULT_SHAPE[role], **changes)
    return SessionResult(ok=True, result=result, usage={"tokens": 100, "cost": 0})


def failed_check(reason="No test covers the bug."):
    lines = [{"line": "The output names the line", "met": False, "why": reason}]
    return answer("checker", verdict="FAIL", lines=lines, reasons=[reason])


def failure(error, retry_at=None):
    return SessionResult(ok=False, error=error, why=f"stub: {error}", retry_at=retry_at)


class StubRunner:
    """A session runner in memory. Sessions end at once unless `hold`; `lose(handle)` is a killed process."""

    def __init__(self, pulls):
        self.pulls = pulls  # the fake GitHub's
        self.scripts, self.sessions, self.started, self.stopped, self.hold = {}, {}, [], [], False

    def script(self, role, *results):
        """What the next sessions of this role return, in order. With nothing scripted: the role's good sample."""
        self.scripts.setdefault(role, []).extend(results)

    def start(self, ctx, role, prompt, workdir, inputs):
        s = self.sessions.get(str(workdir))
        if s is None:
            self.started.append((role, str(workdir)))
            handle = {
                "role": role,
                "host": ctx.host,
                "pid": len(self.started),
                "workdir": str(workdir),
                "started_at": contracts.iso(ctx.now()),
            }
            result = self.scripts[role].pop(0) if self.scripts.get(role) else answer(role)
            for (repo, _), pr in self.pulls.items():
                if result.ok and (repo, pr["head"]["ref"]) == (inputs["repo"], inputs["branch"]):
                    result.commit = pr["head"]["sha"]
                    if inputs.get("commit") not in (None, result.commit):  # as delivery/session.py: it does not run on another commit
                        result = failure("bad-result")
            s = self.sessions[str(workdir)] = {"handle": handle, "result": result, "prompt": prompt, "inputs": inputs}
        return s["handle"]

    def poll(self, ctx, handle):
        s = self.sessions.get(handle["workdir"])
        if s is None or s["result"] is None:
            return failure("lost")
        return None if self.hold else copy.deepcopy(s["result"])

    def stop(self, ctx, handle):
        self.stopped.append(handle["workdir"])
        self.lose(handle)

    def lose(self, handle):
        self.sessions[handle["workdir"]]["result"] = None


# ---- the world ----

FUNNEL = (STATE.INBOX, STATE.BACKLOG, STATE.PARKED, STATE.SHAPING, STATE.RETHINK, STATE.MERGED, STATE.DROPPED)
CLAIMED = (STATE.TAKEN, STATE.BUILDING, STATE.SENT_BACK, STATE.CHECKING, STATE.CI, STATE.YOUR_MERGE, STATE.MERGING)
WITH_PR = (STATE.SENT_BACK, STATE.CHECKING, STATE.CI, STATE.YOUR_MERGE, STATE.MERGING, STATE.DONE)


class World:
    """A site in memory: org lab, its site repo, one target repo at readiness level 1. Values: the template config, plus `cfg`."""

    def __init__(self, identity="machine-user", **cfg):
        self.cfg = config.parse(TEMPLATE.read_text(encoding="utf-8")) | {"enabled_repos": [TARGET]} | cfg
        self.core, self.server, *_ = make_core(identity)
        self.gh, self.runner, self.levels, self.offset = FakeGH(), StubRunner(self.server.pulls), {TARGET: 1}, timedelta(0)
        self.slept = timedelta(0)
        for name, f in board_fields.spec()["issue-fields"].items():
            gh_fields.create_issue_field(self.core, ORG, name, f["type"], f["options"])
        self.server.as_app = True
        self.gh.issue_fields = lambda: [{"id": f["id"], "name": f["name"]} for f in self.server.issue_fields.get(ORG, [])]
        self.server.now = lambda: contracts.utcnow() + self.offset
        self.filed = []  # (idea, source, parent) given to file_idea

    def __enter__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._home = os.environ.get("AGENT_FACTORY_HOME")
        os.environ["AGENT_FACTORY_HOME"] = self._tmp.name  # the event log and ctx.home go there
        github.use(self.gh)
        words.forget()
        return self

    def __exit__(self, *exc):
        if self._home is None:
            del os.environ["AGENT_FACTORY_HOME"]
        else:
            os.environ["AGENT_FACTORY_HOME"] = self._home
        self._tmp.cleanup()
        if not any(exc):
            assert not words.jargon(), words.jargon()

    def advance(self, seconds, asleep=False):
        self.offset += timedelta(seconds=seconds)
        self.slept += timedelta(seconds=seconds if asleep else 0)

    def ctx(self, **over):
        """A new ctx, as the loop makes one each tick (and as a restarted loop would)."""
        args = {
            "org": ORG, "cfg": self.cfg, "core": self.core, "read_board": self.board, "host": "mac", "sessions": self.runner,
            "clock": lambda: contracts.utcnow() + self.offset, "filing": self,
            "uptime": lambda: time.monotonic() + (self.offset - self.slept).total_seconds(), "levels": lambda repo, cfg: self.levels.get(repo, 0),
        }  # fmt: skip
        return contracts.Ctx(**{**args, **over})

    def board(self):
        return [contracts.BoardItem(name, dict(fields)) for name, fields in self.gh.items.items()]

    def tick(self, found):
        return pipeline.tick(self.ctx(), found)

    def status(self, item):
        return self.gh.items[item]["Status"]

    def fields(self, item):
        return self.ctx().fields(item)

    def events(self):
        return contracts.read_events(events.path())[0]

    def file_idea(self, ctx, idea, source, parent):
        self.filed.append((idea, source, parent))
        return self.put(STATE.INBOX, title=idea["title"], **{SOURCE_FIELD: source})

    def post(self, item, body, **author):
        """A comment that somebody else wrote: `author` is what GitHub says of who (user=, performed_via_github_app=)."""
        made = issues.comment(self.core, *self.ctx().issue(item), body)
        self.server.comments[made["id"]] |= {"user": {"login": "someone", "id": 9001, "type": "User"}, "performed_via_github_app": None}
        self.server.comments[made["id"]] |= author
        return made["id"]

    def drag(self, item, state):
        """A human moves the card: the Status changes, the `Code status` marker does not."""
        self.gh.items[item]["Status"] = state

    def put(self, state, job_type=JOB.FIX, title="Report the line number", **fields):
        """A new item in `state`, with everything the stages before it would have left on GitHub. Returns its full name."""
        ctx, funnel = self.ctx(), state in FUNNEL
        kind = JOB.IDEA if funnel else job_type
        sections = {n: f"{n} text." for n in ontology.default().jobtypes[kind]["required-sections"] if n != "Done when"}
        body = "\n\n".join(f"### {n}\n\n{t}" for n, t in sections.items())
        if not funnel:
            body += "\n\n### Done when\n\n- [ ] The output names the line (verify: test tests/test_lines.py)"
        number = issues.create(self.core, WORK, title, body, ontology.default().jobtypes[kind]["github-type"])["number"]
        item = ontology.full_name("factory-site", "idea" if funnel else "ticket", number)

        have = {"Status": state, "Code status": state, "Since": contracts.iso(ctx.now()), SOURCE_FIELD: SOURCE.YOU}
        if state != STATE.INBOX:
            value = {STATE.PARKED: 0.5, STATE.BACKLOG: 1}.get(state, 3)
            have |= {IMPACT: 3, CONFIDENCE: "medium", SIZE: "S", VALUE: value}
        if not funnel:
            have |= {PRIORITY: "p2", TARGET_REPO: TARGET}
        if state in CLAIMED:
            have |= {WORKER: ctx.worker}
        have |= fields
        self.gh.items[item] = {f: v for f, v in have.items() if f not in contracts.ISSUE_FIELDS}
        ctx.write_fields(item, {f: v for f, v in have.items() if f in contracts.ISSUE_FIELDS})
        if state in (*CLAIMED, STATE.BLOCKED, STATE.DONE):
            self._claimed(ctx, item, state, title, body)
        if state in (STATE.DONE, STATE.MERGED, STATE.DROPPED):
            reason = {STATE.DONE: "completed", STATE.MERGED: "duplicate"}.get(state, "not_planned")
            issues.close(self.core, WORK, number, reason)
        return item

    def _claimed(self, ctx, item, state, title, body):
        claim = contracts.new_claim(ctx, item, state) | {"branch": f"factory/{contracts.key(item)[1]}"}
        if state == STATE.BUILDING:
            workdir = runner.session_dir(ctx, claim["run_id"], "builder", 0)
            claim["session"] = runner.start_session(ctx, "builder", "build it", workdir, {"repo": TARGET, "branch": claim["branch"]})
        if state in WITH_PR:
            text = contracts.pr_body(ctx, item, title, body, "Added line numbers.")
            pr = pulls.open_pr(self.core, TARGET, claim["branch"], "main", title, text)
            claim["pr"] = f"{TARGET}#{pr['number']}"
        contracts.save_claim(ctx, item, claim)
        if state in (STATE.CI, STATE.MERGING, STATE.YOUR_MERGE, STATE.DONE):
            head = self.server.pulls[contracts.parse_ref(claim["pr"])]["head"]["sha"]
            contracts.add_note(ctx, item, "checker-verdict", GOOD["checker-verdict"] | {"commit": head}, "PASS")
        if state in (STATE.MERGING, STATE.YOUR_MERGE, STATE.DONE):
            self.checks(item, "success")
        if state == STATE.SENT_BACK:
            contracts.add_note(ctx, item, "send-back", GOOD["send-back"], "Sent back")
            self.gh.items[item][contracts.ROUNDS] = 1
        if state == STATE.BLOCKED:
            ctx.write_fields(item, {contracts.BLOCK_REASON: REASON.NEEDS_DECISION})
            contracts.end(ctx, item, f"blocked, {REASON.NEEDS_DECISION}")
        if state == STATE.DONE:
            pulls.squash_merge(self.core, *contracts.parse_ref(claim["pr"]))
            contracts.end(ctx, item, "done")

    def claim(self, item):
        return contracts.read_claim(self.ctx(), item)[1]

    def checks(self, item, conclusion):
        """The CI result of the item's PR: success or failure."""
        repo, number = contracts.parse_ref(self.claim(item)["pr"])
        sha = self.server.pulls[(repo, number)]["head"]["sha"]
        self.server.check_runs[(repo, sha)] = [{"name": "ci", "status": "completed", "conclusion": conclusion}]


# ---- stub stages: the shortest path from Ready to Done through the contracts. Not the real rules. ----


def _claim(ctx, item):
    if contracts.is_split_parent(ctx, item) or contracts.limited_until(ctx):
        return
    claim = contracts.take_claim(ctx, item, "claimed")
    if claim is None:
        return
    if claim["branch"] is None:
        contracts.update_claim(ctx, item, branch=f"factory/{contracts.key(item)[1]}")
    ctx.move(item, STATE.TAKEN, "top Ready item")


def _session(ctx, item, role, n):
    """The stage's session: (True when it was only started now, its result or None)."""
    claim = contracts.read_claim(ctx, item)[1]
    workdir = runner.session_dir(ctx, claim["run_id"], role, n)
    handle = runner.session_of(claim, workdir)
    if handle is None:
        inputs = {"repo": TARGET, "branch": claim["branch"]}
        contracts.update_claim(ctx, item, session=runner.start_session(ctx, role, f"{role}: {item}", workdir, inputs), step=role)
        return True, None
    return False, runner.poll_session(ctx, handle)


def _build(ctx, item):
    state, last = ctx.fields(item)["Status"], contracts.feedback(ctx, item)
    started, got = _session(ctx, item, "builder", last["round"] if last else 0)
    if state != STATE.BUILDING:
        ctx.move(item, STATE.BUILDING, "session started")
        return
    if started or got is None or not got.ok:
        return
    if got.verdict == contracts.IDEA_INVALID:
        contracts.end(ctx, item, "rethink", STATE.RETHINK, got.result["summary"], **got.usage)
        return
    if contracts.read_claim(ctx, item)[1]["pr"] is None:
        issue = issues.get(ctx.core, *ctx.issue(item))
        body = contracts.pr_body(ctx, item, issue["title"], issue["body"], got.result["summary"])
        pr = pulls.open_pr(ctx.core, TARGET, contracts.read_claim(ctx, item)[1]["branch"], "main", issue["title"], body)
        contracts.update_claim(ctx, item, pr=f"{TARGET}#{pr['number']}")
    ctx.move(item, STATE.CHECKING, "PR open", **got.usage)


def _check(ctx, item):
    _, got = _session(ctx, item, "checker", int(ctx.fields(item).get(contracts.ROUNDS) or 0))
    if got is None or not got.ok:
        return
    contracts.add_note(ctx, item, "checker-verdict", got.result | {"commit": got.commit}, got.verdict)
    if got.verdict == "PASS":
        ctx.move(item, STATE.CI, "checker PASS", **got.usage)
    else:
        contracts.send_back(ctx, item, "checker", got.result["reasons"], **got.usage)


def _ci(ctx, item):
    repo, number = contracts.parse_ref(contracts.read_claim(ctx, item)[1]["pr"])
    runs = pulls.checks(ctx.core, repo, pulls.get(ctx.core, repo, number)["head"]["sha"])
    state = pulls.checks_state(runs)
    if state == "failure":
        contracts.send_back(ctx, item, "ci", ["CI is red"])
    elif state == "success":
        ctx.move(item, STATE.MERGING if contracts.level(ctx, repo) == 1 else STATE.YOUR_MERGE, "CI green")


def _merge(ctx, item):
    repo, number = contracts.parse_ref(contracts.read_claim(ctx, item)[1]["pr"])
    if ctx.fields(item)["Status"] == STATE.MERGING:
        pulls.squash_merge(ctx.core, repo, number)
    elif not pulls.get(ctx.core, repo, number)["merged"]:
        return
    issues.close(ctx.core, *ctx.issue(item), "completed")
    contracts.end(ctx, item, "done", STATE.DONE, "merged")


STAGES = {
    "claim": SimpleNamespace(handles=[STATE.READY], run=_claim),
    "build": SimpleNamespace(handles=[STATE.TAKEN, STATE.BUILDING, STATE.SENT_BACK], run=_build),
    "check": SimpleNamespace(handles=[STATE.CHECKING], run=_check),
    "ci": SimpleNamespace(handles=[STATE.CI], run=_ci),
    "merge": SimpleNamespace(handles=[STATE.MERGING, STATE.YOUR_MERGE], run=_merge),
}
