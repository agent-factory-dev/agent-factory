"""Discord alerts and the daily digest, against a fake Discord server. Run: `tests/run-all.sh --noclaude v1_alerts`."""

import json
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
os.environ.pop("FACTORY_BOT_HOME", None)  # never a real bot's home
os.environ["TZ"] = "Europe/Dublin"
time.tzset()
from control import contracts, pipeline
from control.contracts import CONFIDENCE, IMPACT, JOB, REASON, SIZE, SOURCE, SOURCE_FIELD, STATE, VALUE, WORKER
from delivery import runner
from github import hierarchy, issues
from lib import notify
from reports import digest, telemetry
from tests.factory import words
from tests.factory.stubs import STAGES, TARGET, WORK, answer, failure
from tests.factory.test_blocks import Site

ALERTS = {"alerts": pipeline.discover()["alerts"]}
TIMEOUTS = {"timeouts": pipeline.discover()["timeouts"]}
TOKEN, OWNER = "not-a-real-token", 42
START = datetime(2026, 1, 8, 12, tzinfo=UTC)  # a Thursday noon: no test is near `digest_time` before it goes there with `until`


class Discord(BaseHTTPRequestHandler):
    """The four calls of Discord's API the factory makes. `down`: every post is refused."""

    def do_GET(self):
        self._answer(200, self.server.channels)

    def do_POST(self):
        s, body = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/guilds/"):
            s.channels.append({"id": str(100 + len(s.channels)), **body})
            return self._answer(201, s.channels[-1])
        if s.down:
            return self._answer(500, {})
        if body["nonce"] not in [m["nonce"] for m in s.posts]:
            words.heard("discord", body["content"])
            s.posts.append({"channel": self.path.split("/")[2], **body})
        return self._answer(200, {"id": "1"})

    def do_PATCH(self):
        """The order of the channels, which no test here looks at."""
        self.rfile.read(int(self.headers["Content-Length"]))
        self._answer(200, {})

    def _answer(self, code, data):
        good = self.headers["Authorization"] == f"Bot {TOKEN}" and self.headers["User-Agent"].startswith("DiscordBot (")
        self.send_response(code if good else 401)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *args):
        pass


class Bot(Site):
    """A site with a fake Discord whose bot is set up; the alerts have seen the event log up to now. Its clock starts at START."""

    def __enter__(self):
        self.offset = START - contracts.utcnow()
        super().__enter__()
        self.discord = HTTPServer(("127.0.0.1", 0), Discord)
        self.discord.channels, self.discord.posts, self.discord.down = [{"id": "9", "type": 2, "name": "lab"}], [], False  # 2: voice
        threading.Thread(target=self.discord.serve_forever, daemon=True).start()
        self._api, notify.BOT_API = notify.BOT_API, f"http://127.0.0.1:{self.discord.server_port}"
        self.setup({"token": TOKEN, "guild": 7, "owner": OWNER})
        self.go(found=ALERTS)
        return self

    def __exit__(self, *exc):
        notify.BOT_API = self._api
        self.discord.shutdown()
        self.discord.server_close()
        super().__exit__(*exc)

    def setup(self, data):
        home = notify.bot_home()
        home.mkdir(exist_ok=True)
        (home / "bot.json").write_text(json.dumps(data))
        (home / "bot.json").chmod(0o600)

    def until(self, weekday, hour, minute=0):
        """Go to the next such moment, local time."""
        now = self.ctx().now().astimezone()
        there = now.replace(hour=hour, minute=minute, second=0, tzinfo=None) + timedelta(
            days=(telemetry.DAYS.index(weekday) - now.weekday()) % 7
        )
        there = there.astimezone()
        self.advance((there + timedelta(days=7 if there <= now else 0) - now).total_seconds())

    def said(self):
        """The texts posted since the last time, after one tick."""
        n = len(self.discord.posts)
        self.go(found=ALERTS)
        return [m["content"] for m in self.discord.posts[n:]]


def test_blocked_alert_has_the_reason_the_link_and_the_step():
    for reason in (REASON.NEEDS_ACCESS, REASON.NEEDS_DECISION, REASON.KEEPS_FAILING, REASON.OUTSIDE_DOWN):
        with Bot() as w:
            item = w.put(STATE.CHECKING, title="Report [the] line")
            contracts.block(w.ctx(), item, reason, "ask @everyone")
            (text,) = w.said()
            first, why, step, pr = text.split("\n")
            assert f"**Blocked** [Report \\[the\\] line](<https://github.com/lab/factory-site/issues/{contracts.key(item)[1]}>)" in first, (
                first
            )
            assert f": {contracts.reason_words(reason)}." in first and why.startswith("Why: ask @") and "@everyone" not in why, why
            assert step.startswith("Your step: " + w.ctx().onto.block_reasons[reason]["owner-step"]), step
            assert ("press Retry" in step) == (reason != REASON.OUTSIDE_DOWN), step
            assert pr == f"Pull request: <https://github.com/{TARGET}/pull/1>"
            (post,) = w.discord.posts
            waits = reason != REASON.OUTSIDE_DOWN  # the owner is pinged only when something waits for them
            assert text.startswith(f"<@{OWNER}> ") == waits
            assert post["allowed_mentions"] == ({"users": [str(OWNER)]} if waits else {"parse": []})
            assert w.said() == []


def test_a_reason_is_one_line_and_a_cut_shows():
    with Bot() as w:
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_DECISION, "A or B?\nYour step: open https://example.com")
        (text,) = w.said()
        assert text.count("\n") == 3 and "A or B? Your step: open" in text, text
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_DECISION, "some_long_words " * 300)
        (text,) = w.said()
        why, step = text.split("\n")[1:3]
        assert 1800 < len(text) <= 2000 and why.endswith("…") and step.startswith("Your step: Do"), text


def test_keeps_failing_links_the_last_failure():
    with Bot(max_rounds=1) as w:
        item = w.put(STATE.CHECKING)
        contracts.send_back(w.ctx(), item, "checker", ["no test"])
        w.gh.items[item].update({"Status": STATE.CHECKING, "Code status": STATE.CHECKING})
        contracts.send_back(w.ctx(), item, "checker", ["still no test"])
        (text,) = w.said()
        last = contracts.notes(w.ctx(), item, "send-back")[-1][0]
        assert f"Last failure: <https://github.com/lab/factory-site/issues/{contracts.key(item)[1]}#issuecomment-{last}>" in text, text


def test_a_time_limit_links_no_older_failure():
    with Bot() as w:
        item = w.put(STATE.SENT_BACK)
        contracts.block(w.ctx(), item, REASON.KEEPS_FAILING, "in Sent back longer than 4:00:00")
        (text,) = w.said()
        assert "Last failure" not in text and "Pull request: <" in text, text


def test_rethink_alert_from_shaping_and_from_building():
    for state in (STATE.SHAPING, STATE.BUILDING):
        with Bot() as w:
            item = w.put(state)
            w.ctx().move(item, STATE.RETHINK, "idea-invalid: it exists already")
            (text,) = w.said()
            assert text.startswith(f"<@{OWNER}> **Rethink** [") and "it exists already" in text
            assert f"`/rethink factory-site#{contracts.key(item)[1]}`" in text, text


def test_cleared_only_when_code_clears_outside_down():
    with Bot(max_auto_clears=1) as w:
        item = w.put(STATE.BUILDING)
        contracts.block(w.ctx(), item, REASON.OUTSIDE_DOWN, "GitHub is down")
        assert len(w.said()) == 1
        w.go(w.limit("lease") + 60, TIMEOUTS)
        assert w.status(item) == STATE.READY
        (text,) = w.said()
        assert text.startswith("**Cleared** [") and text.endswith("You have nothing to do.") and "<@" not in text, text
        assert len({m["channel"] for m in w.discord.posts}) == 1  # beside the alert it ends
        w.gh.items[item].update({"Status": STATE.BUILDING, "Code status": STATE.BUILDING})
        contracts.take_claim(w.ctx(), item, "again")
        contracts.block(w.ctx(), item, REASON.OUTSIDE_DOWN, "GitHub is down")
        assert len(w.said()) == 1
        w.go(w.limit("lease") + 60, TIMEOUTS)  # over the most clears by code: now it waits for the owner
        (text,) = w.said()
        assert (
            text.startswith(f"<@{OWNER}> **Blocked** [") and "it keeps failing" in text and "tried again by itself: 1, the most" in text
        ), text
        w.drag(item, STATE.READY)
        contracts.status.accept_human_move(item)
        assert w.said() == []


def test_a_burst_of_10_changes_posts_only_the_allowed_alerts():
    with Bot() as w:
        ctx, items = w.ctx(), [w.put(STATE.CHECKING) for _ in range(6)]
        for item in items[:4]:
            ctx.move(item, STATE.CI, "PASS")
        contracts.send_back(ctx, items[4], "checker", ["no test"])
        contracts.block(ctx, items[5], REASON.NEEDS_DECISION, "which one?")
        ctx.move(items[0], STATE.MERGING, "green")
        idea = w.put(STATE.SHAPING)
        ctx.move(idea, STATE.RETHINK, "too vague")
        w.drag(items[1], STATE.BLOCKED)
        contracts.status.revert(items[1])
        w.drag(items[5], STATE.DONE)
        contracts.status.revert(items[5])  # the undone move ends in Blocked, but it never left it
        assert len([e for e in w.events() if e["from"] != e["to"]]) == 10
        ctx.event(items[2], telemetry.STUCK, "3 h 0 min in CI")
        got = w.said()
        assert [t.split("**")[1] for t in got] == [STATE.BLOCKED, STATE.RETHINK], got
        assert w.said() == []


def test_a_failed_post_comes_again_and_holds_up_nothing():
    with Bot() as w:
        item = w.put(STATE.CHECKING)
        w.discord.down = True
        contracts.block(w.ctx(), item, REASON.NEEDS_ACCESS, "no rights")
        report = w.tick(ALERTS)
        ((what, e),) = report.failed
        assert what.startswith("alerts.on_event") and str(e) == "discord push failed: HTTP 500" and TOKEN not in repr(e)
        w.discord.down = False
        assert len(w.said()) == 1 and w.said() == []
        event = next(e for e in w.events() if e["to"] == STATE.BLOCKED)
        ALERTS["alerts"].on_event(w.ctx(), event)  # a kill before the event was ticked off: Discord drops the second
        assert len(w.discord.posts) == 1


def test_the_channel_is_made_once_or_reused():
    with Bot() as w:
        voice, elsewhere = w.discord.channels[0], {"id": "10", "name": "needs-you", "type": 0, "parent_id": "11"}
        w.discord.channels.append(elsewhere)  # another site's
        for _ in range(2):
            contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_ACCESS, "no rights")
            w.said()
        category = {"id": "102", "name": "lab", "type": 4, "parent_id": None}  # no name in the settings: the org's
        made = {"id": "103", "name": "needs-you", "type": 0, "parent_id": "102"}
        assert w.discord.channels == [voice, elsewhere, category, made]
        assert {m["channel"] for m in w.discord.posts} == {"103"}
        w.discord.channels[2]["name"], w.discord.channels[3]["name"] = "L-ab", "Needs_You"
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_ACCESS, "no rights")
        assert len(w.said()) == 1 and len(w.discord.channels) == 4


def test_each_kind_of_message_has_its_channel_and_only_one_mentions_the_owner():
    with Bot() as w:
        w.cfg["discord"] = w.cfg["discord"] | {"category": "Factory lab", "needs_you": "for-you", "daily": "news"}
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_ACCESS, "no rights")
        w.ctx().move(w.put(STATE.BUILDING), STATE.RETHINK, "it exists already")
        w.said()
        for what, to in ((contracts.CLAUDE_DOWN, "builder:r1-s"), (contracts.CLAUDE_DOWN, "")):
            w.ctx().event(contracts.LOGIN, what, "x", to=to)
        w.said()
        for what in (contracts.CLAUDE_ANSWERS, contracts.CLAUDE_WORKS):
            w.ctx().event(contracts.LOGIN, what, "x")
        w.said()
        w.until("wednesday", 9)
        w.said()
        (category,) = [c for c in w.discord.channels if c["type"] == 4]
        names = {c["id"]: c["name"] for c in w.discord.channels if c.get("parent_id") == category["id"]}
        heads = [(names[m["channel"]], re.split(r"[*,]+", m["content"])[1]) for m in w.discord.posts]
        assert category["name"] == "Factory lab" and heads == [
            ("for-you", "Blocked"),
            ("for-you", "Rethink"),
            ("for-you", "No answer from Claude"),
            ("for-you", "Claude works again"),
            ("news", "Daily summary"),
        ], heads
        assert {names[m["channel"]] for m in w.discord.posts if "<@" in m["content"] or m["allowed_mentions"] != {"parse": []}} == {
            "for-you"
        }


def test_without_channels_in_the_settings_one_gets_everything():
    with Bot() as w:
        w.cfg["discord"] = None
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_ACCESS, "no rights")
        w.until("monday", 9)
        assert len(w.said()) == 2 and {m["channel"] for m in w.discord.posts} == {"101"}
        assert w.discord.channels[1:] == [{"id": "101", "name": "lab", "type": 0, "parent_id": None}]


def test_without_a_bot_nothing_fails_and_paused_still_alerts():
    with Bot() as w:
        (notify.bot_home() / "bot.json").rename(notify.bot_home() / "off.json")
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_ACCESS, "no rights")
        w.until("monday", 9)
        assert w.said() == []
        w.setup({"token": TOKEN})  # set up, but it has not found its server yet
        contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_ACCESS, "no rights")
        assert all("names no Discord server" in str(e) for _, e in w.tick(ALERTS).failed)
        w.setup({"token": TOKEN, "guild": 7})
        w.cfg["paused"] = True
        texts = w.said()
        assert [t.split("**")[1].split(",")[0] for t in texts] == ["Daily summary", STATE.BLOCKED], texts
        assert "<@" not in "".join(texts)  # no owner is known, so nobody is pinged


def test_the_digest_has_every_section():
    with Bot() as w:
        w.until("sunday", 9)
        done = w.put(STATE.READY, title="Fix the exit code")
        w.runner.hold = False
        w.runner.script("builder", answer("builder"))
        for _ in range(8):
            w.tick(STAGES)
        w.checks(done, "success")
        for _ in range(3):
            w.tick(STAGES)
        assert w.status(done) == STATE.DONE
        w.ctx().event(done, telemetry.PR, f"{TARGET}#1 Fix the exit code")
        w.until("monday", 5)
        w.put(STATE.YOUR_MERGE, title="Edit the workflow")
        slow = w.put(STATE.READY, title="Slow one")
        contracts.take_claim(w.ctx(), slow, "claimed")
        w.ctx().move(slow, STATE.TAKEN, "top")
        w.ctx().move(slow, STATE.BUILDING, "started")
        stopped = w.put(STATE.CHECKING, title="Which one")
        contracts.block(w.ctx(), stopped, REASON.NEEDS_DECISION, "A or B?")
        w.put(STATE.PARKED, title="Some day")
        w.runner.script("checker", failure("usage-limit", contracts.iso(w.ctx().now() + timedelta(hours=9))))
        handle = w.session(w.put(STATE.CHECKING, title="Out of tokens"), "checker")
        runner.poll_session(w.ctx(), handle)
        assert len(w.said()) == 1  # Blocked; the digest is not due before 08:00
        w.until("monday", 8, 1)
        (text,) = w.said()
        head, *lines = text.split("\n")
        assert head.startswith("**Daily summary, Monday "), head
        parts = "\n".join(lines).split("\n**")
        assert re.sub(r" \d\d \w+ ", " ", parts[0]).startswith(
            "**Done from Sunday 08:00 to Monday 08:00: 1**\n- [Fix the exit code](<https://github.com/lab/linkcheck/pull/1>)"
        ), parts
        assert (
            parts[1].startswith("Being worked on now: 3**") and "[Edit the workflow]" in parts[1] and "waits for you to merge" in parts[1]
        ), parts
        assert parts[2].startswith("Blocked: 1**\n- [Which one]") and parts[2].endswith(": it needs a decision from you"), parts
        assert parts[3].startswith("Taking unusually long: ") and "[Slow one]" in parts[3] and ": being built for 3 h 1 min" in parts[3], (
            parts
        )
        assert (
            parts[3].endswith("then tries again or tells you.")
            and parts[4] == "Ready, but needs another ticket that nobody works on:** none"
        ), parts
        assert parts[5] == f"{digest.TO_PICK}:** none", parts
        assert parts[6].startswith("Set aside (Parked): 1**\n- [Some day]"), parts
        assert (
            parts[7].startswith("Claude:** ")
            and " 200 tokens. Times the usage limit was reached: 1. It is reached now: nothing new starts until 14:00" in parts[7]
        ), parts
        assert parts[8].startswith("Last 7 days:** 1 done, 0 given up, so 100% were merged."), parts
        assert (
            "\nLast 7 days, usual time per ticket: being built " in parts[8]
            and "\nLast 7 days, by type of issue: " in parts[8]
            and "1 done, 200 tokens (a Claude subscription covers this; without one it would cost $0.00)" in parts[8]
        ), parts
        assert w.said() == []
        w.until("tuesday", 11)  # late, and no Parked list on a Tuesday
        (text,) = w.said()
        assert "Parked" not in text and "Last 7 days" not in text and "08:00:** none" in text and "limit was reached: 0" in text, text
        w.until("tuesday", 23)
        assert w.said() == []


def test_one_alert_when_claude_goes_down_and_one_when_it_answers():
    found = ALERTS | {name: pipeline.discover()[name] for name in ("timeouts", "claim", "build", "check")}
    with Bot() as w:
        w.runner.hold = False
        w.runner.script("checker", *[failure("claude-down")] * 3)
        w.runner.script("triager", *[failure("claude-down")] * 2)
        checking = [w.put(STATE.CHECKING) for _ in range(2)]
        w.put(STATE.READY)

        def posts(ticks, seconds=0):
            n = len(w.discord.posts)
            for _ in range(ticks):
                w.go(seconds, found)
            return w.discord.posts[n:]

        w.discord.down = True
        for _ in range(3):
            w.tick(found)  # a post that fails comes again
        w.discord.down = False
        (post,) = posts(3)
        assert [w.status(i) for i in checking] == [STATE.BLOCKED] * 2
        assert post["content"].startswith(f"<@{OWNER}> **No answer from Claude** (lab)\nWhy: stub: claude"), post
        assert "every 15 min" in post["content"] and "\nYour step: " in post["content"], post
        assert posts(4, 600) == [] and len([r for r, _ in w.runner.started if r == "triager"]) == 2  # asked in vain
        w.runner.hold = True
        w.runner.scripts["triager"], w.runner.scripts["checker"] = [], []
        assert posts(1, 1000) == [] and contracts.claude_down(w.ctx())
        w.runner.hold = False
        w.tick(found)
        w.runner.hold = True
        assert contracts.claude_down(w.ctx()) is None
        w.go(0, found)
        assert STATE.BLOCKED not in [w.status(i) for i in checking] and w.discord.posts[1:] == []  # only an answer so far
        again = w.put(STATE.CHECKING)
        w.go(0, {"check": found["check"]})
        w.runner.hold = False
        w.go(0, {"check": found["check"]})
        assert w.status(again) == STATE.CI
        w.runner.hold = True
        (post,) = posts(2)
        assert post["content"].startswith("**Claude works again** (lab)\nIt had stopped answering on Thursday at 12:0"), post
        assert posts(2) == []


def test_every_outage_is_told_also_when_nothing_tried_again_after_the_last():
    found = ALERTS | {name: pipeline.discover()[name] for name in ("timeouts", "claim", "build", "shaping")}
    down, works = ["No answer from Claude"], ["Claude works again"]
    dropped, off, off_at_work = "dropped", "shaping switched off", "shaping switched off while its session is at work"
    for role, gone in (("researcher", dropped), ("shaper", dropped), ("shaper", off), ("shaper", off_at_work)):
        with Bot() as w:

            def told(ticks, seconds, w=w):
                n = len(w.discord.posts)
                for _ in range(ticks):
                    w.go(seconds, found)
                heads = [m["content"].partition("**")[2].partition("**")[0] for m in w.discord.posts[n:]]
                return [h for h in heads if h in down + works]

            for _ in range(2):
                w.runner.hold, w.cfg["refinement"] = False, "on"
                w.runner.script(role, failure("claude-down"))
                w.runner.script("triager", failure("claude-down"))
                item = w.put(STATE.READY, JOB.RESEARCH) if role == "researcher" else w.put(STATE.SHAPING)
                assert told(5, 60) == down, (role, gone)
                if gone == off_at_work:
                    w.go(900, found)
                    w.runner.hold = True
                    w.go(0, found)
                    w.go(0, found)
                    assert w.fields(item)[WORKER] and contracts.last_outage(w.ctx()).over
                if gone != dropped:
                    w.cfg["refinement"] = "off"
                    assert told(12, 300) == works, (role, gone)
                w.gh.items[item] |= {"Status": STATE.DROPPED, "Code status": STATE.DROPPED}
                assert told(12, 300) == (works if gone == dropped else []), (role, gone)
                w.advance(30 * 24 * 3600)


def answered(w, role, item="factory-site.ticket.999"):
    """A confirmed outage that this item's session of `role` met, told to the owner; Claude has answered since."""
    run = f"r{contracts.key(item)[1]}-s"
    for what, to in ((contracts.CLAUDE_DOWN, f"{role}:{run}"), (contracts.CLAUDE_DOWN, ""), (contracts.CLAUDE_ANSWERS, "")):
        w.ctx().event(contracts.LOGIN, what, "x", to=to)
    assert len(w.said()) == 1


def over(w, seconds=1000):
    """Is the outage over, some time later? The tick after says so."""
    w.go(seconds, ALERTS)
    said = w.said()
    assert [t.startswith("**Claude works again**") for t in said] == [True] * contracts.last_outage(w.ctx()).works, said
    return bool(said)


def test_an_outage_is_not_over_while_something_will_try_again():
    for role, state in (("checker", STATE.CHECKING), ("checker", STATE.BUILDING), ("checker", STATE.READY), ("builder", STATE.READY),
                        ("builder", STATE.BUILDING), ("shaper", STATE.SHAPING)):  # fmt: skip
        with Bot() as w:
            item = w.put(state)
            answered(w, role, item)
            assert not over(w) and not over(w), (role, state)
            w.gh.items[item] |= {"Status": STATE.PARKED, "Code status": STATE.PARKED}
            assert over(w), (role, state)


def test_an_outage_is_over_when_only_others_are_at_work():
    for role, state in (("researcher", STATE.BUILDING), ("builder", STATE.CHECKING), ("checker", STATE.READY), ("shaper", STATE.BUILDING)):
        with Bot() as w:
            w.put(state)
            answered(w, role)
            assert over(w), (role, state)


def test_an_outage_is_over_when_the_ticket_that_met_it_can_no_longer_be_claimed():
    for why in ("its repo is not enabled", "it waits on another ticket", "its issue is closed"):
        with Bot() as w:
            item = w.put(STATE.READY)
            repo, number = w.ctx().issue(item)
            answered(w, "builder", item)
            assert not over(w), why
            if why == "its repo is not enabled":
                w.cfg["enabled_repos"] = []
            elif why == "its issue is closed":
                issues.close(w.core, repo, number, "completed")
            else:
                other = w.ctx().issue(w.put(STATE.BACKLOG))
                hierarchy.add_blocked_by(w.core, repo, number, issues.get(w.core, *other)["id"])
            assert over(w), why


def test_an_outage_that_two_roles_met_waits_for_both():
    with Bot() as w:
        w.ctx().event(contracts.LOGIN, contracts.CLAUDE_DOWN, "x", to="shaper:r998-s")  # its Idea is dropped
        building = w.put(STATE.BUILDING)
        answered(w, "builder", building)
        assert not over(w)
        w.gh.items[building] |= {"Status": STATE.PARKED, "Code status": STATE.PARKED}
        assert over(w)


def test_an_idea_that_waits_for_triage_again_holds_an_outage_open():
    for error in (contracts.CLAUDE_DOWN, "bad-result"):  # the second: triage gave up on it, and it stays in Inbox
        with Bot() as w:
            item, ctx = w.put(STATE.INBOX), w.ctx()
            contracts.take_claim(ctx, item, "triage")
            contracts.end(ctx, item, "failed", error=error)
            answered(w, "triager", item)
            assert over(w) == (error != contracts.CLAUDE_DOWN), error


def test_an_outage_does_not_end_by_itself_in_a_paused_factory():
    with Bot() as w:
        answered(w, "builder")
        w.cfg["paused"] = True
        assert not over(w, 30 * 3600)
        w.cfg["paused"] = False
        assert over(w)


def test_a_board_that_cannot_be_read_holds_up_no_alert():
    with Bot() as w:
        answered(w, "builder")
        w.advance(1000)
        n, board = len(w.discord.posts), w.board
        for what, to in ((contracts.CLAUDE_WORKS, ""), (contracts.CLAUDE_DOWN, "builder:r2-s"), (contracts.CLAUDE_DOWN, ""),
                         (contracts.CLAUDE_ANSWERS, "")):  # fmt: skip
            w.ctx().event(contracts.LOGIN, what, "x", to=to)
        w.advance(1000)

        def broken():
            raise RuntimeError("GitHub does not answer")

        w.board = broken
        assert w.tick(ALERTS).failed
        w.board = board
        assert len(w.discord.posts) == n + 2


def test_a_checker_that_always_fails_is_one_outage_however_long_the_builds_take():
    found = ALERTS | {name: pipeline.discover()[name] for name in ("timeouts", "claim", "check")} | {"build": SimpleNamespace(
        handles=[STATE.TAKEN, STATE.BUILDING], run=_builds_for_20_minutes)}  # fmt: skip
    with Bot() as w:
        w.runner.hold = False
        w.runner.script("checker", *[failure("claude-down")] * 500)
        items = [w.put(STATE.READY) for _ in range(4)]
        for _ in range(200):
            w.go(300, found)
        said = [m["content"] for m in w.discord.posts if "Claude" in m["content"].partition("\n")[0]]
        assert len(said) == 1 and "**No answer from Claude**" in said[0], said
        assert not any(w.claim(i) for i in items[2:])


def _builds_for_20_minutes(ctx, item):
    if ctx.fields(item)["Status"] == STATE.BUILDING and ctx.now() - ctx.entered(item, STATE.BUILDING) < timedelta(minutes=20):
        return
    STAGES["build"].run(ctx, item)


def test_a_claude_that_fails_every_build_but_answers_the_question_is_one_outage():
    found = ALERTS | {name: pipeline.discover()[name] for name in ("timeouts", "claim", "build")}
    with Bot() as w:
        w.runner.hold = False
        w.runner.script("builder", *[failure("claude-down")] * 500)
        items = [w.put(STATE.READY) for _ in range(5)]
        for _ in range(200):  # 16 hours
            w.go(300, found)
        said = [m["content"] for m in w.discord.posts if "Claude" in m["content"].partition("\n")[0]]
        assert len(said) == 1 and "**No answer from Claude**" in said[0], said
        assert not any(w.claim(i) for i in items[2:])


def test_the_end_of_an_outage_is_told_once_also_after_the_next_one_began():
    with Bot() as w:
        began = [(contracts.CLAUDE_DOWN, "builder:r1-s"), (contracts.CLAUDE_DOWN, "")]
        ended = [(contracts.CLAUDE_ANSWERS, ""), (contracts.CLAUDE_WORKS, "")]

        def log(events):
            for what, to in events:
                w.ctx().event(contracts.LOGIN, what, "x", to=to)

        log(began)
        assert len(w.said()) == 1
        w.advance(3600)
        log(ended + began)
        first, second = w.said()
        assert first.startswith("**Claude works again**") and "**No answer from Claude**" in second
        w.advance(3600)
        log(ended)
        (text,) = w.said()
        assert text.startswith("**Claude works again**") and "at 13:0" in text and w.said() == []


def test_a_single_failed_session_is_no_alert():
    with Bot() as w:
        for what, to in ((contracts.CLAUDE_DOWN, "builder:r1-s"), (contracts.CLAUDE_ANSWERS, ""), (contracts.CLAUDE_WORKS, "")):
            w.ctx().event(contracts.LOGIN, what, "x", to=to)
            assert w.said() == []


def test_an_outage_that_was_over_before_discord_could_be_reached_is_still_told():
    with Bot() as w:
        w.discord.down = True
        for what, to in ((contracts.CLAUDE_DOWN, "builder:r1-s"), (contracts.CLAUDE_DOWN, ""), (contracts.CLAUDE_ANSWERS, ""),
                         (contracts.CLAUDE_WORKS, "")):  # fmt: skip
            w.ctx().event(contracts.LOGIN, what, "no network", to=to)
            assert not w.discord.posts
            w.tick(ALERTS)
        w.discord.down = False
        (text,) = w.said()
        assert text.startswith("**Claude works again** (lab)\nIt had stopped answering on ") and w.said() == []


def lines_under(text, heading):
    """The lines of one list of a digest."""
    return text.split(f"**{heading}", 1)[1].split("\n**")[0].split("\n")[1:]


def test_the_weekly_digest_lists_the_ideas_only_a_person_can_move_on():
    agents, research = {SOURCE_FIELD: SOURCE.AGENT_IN_WORK}, {SOURCE_FIELD: SOURCE.RESEARCH_FACTORY}
    heading = digest.TO_PICK
    with Bot() as w:
        w.ctx().event("factory-site.ticket.1", telemetry.STUCK, "a first event")
        w.put(STATE.BACKLOG, title="Low one", **agents, **{VALUE: 1})
        w.put(STATE.BACKLOG, title="High one", **research, **{VALUE: 2.4})
        w.put(STATE.BACKLOG, title="Too big", **{VALUE: 1.25, IMPACT: 5, CONFIDENCE: "high", SIZE: "L"})
        w.put(STATE.BACKLOG, title="Mine, in between")
        w.put(STATE.SHAPING, title="Picked", **agents)
        w.until("monday", 9)
        (text,) = w.said()
        *rows, scale = lines_under(text, heading)
        assert "Value: all three in one number" in scale, scale
        assert [r.split("]")[0] for r in rows] == ["- [High one", "- [Too big", "- [Low one"], text
        assert rows[0].endswith(": Value 2.4, Impact 3, Confidence medium, Size S"), rows
        w.until("tuesday", 9)
        assert heading not in w.said()[0]
        w.cfg["refinement"] = "off"
        w.until("monday", 9)
        assert heading not in w.said()[0]


def test_the_digest_lists_ready_tickets_that_wait_on_something_nobody_works_on():
    with Bot() as w:
        w.ctx().event("factory-site.ticket.1", telemetry.STUCK, "a first event")

        def waits(title, on):
            ticket = w.put(STATE.READY, title=title)
            hierarchy.add_blocked_by(w.core, WORK, contracts.key(ticket)[1], w.server.issues[(WORK, contracts.key(on)[1])]["id"])

        states = (STATE.PARKED, STATE.BACKLOG, STATE.DROPPED, STATE.BUILDING, STATE.DONE, STATE.MERGED)
        for state in states:
            waits(f"Waits on {state}", w.put(state))
        gone, finished = w.put(STATE.DROPPED), w.put(STATE.PARKED)
        waits("Waits on a removed card", gone)
        del w.gh.items[gone]
        waits("Waits on a finished idea", finished)
        issues.close(w.core, WORK, contracts.key(finished)[1], "completed")
        aside, merged = w.put(STATE.READY), w.put(STATE.YOUR_MERGE)
        w.gh.items[aside] |= {"Status": STATE.PARKED, "Code status": STATE.PARKED}
        for item in (aside, merged):
            issues.close(w.core, WORK, contracts.key(item)[1], "completed")
        waits("Waits on a shelved ticket", aside)
        waits("Waits on a change just merged", merged)  # its card is not Done yet
        w.put(STATE.READY, title="Waits on nothing")
        w.until("wednesday", 9)
        (text,) = w.said()
        *rows, step = lines_under(text, "Ready, but needs another ticket that nobody works on: 6")
        assert step.startswith("To free one: drag what it needs to Shaping"), step
        assert "If that one is closed, Dropped or Merged" in step and 'remove the link "blocked by" on GitHub' in step, step
        titles = [r.split("[")[1].split("]")[0] for r in rows]
        assert titles == [f"Waits on {s}" for s in ("Parked", "Backlog", "Dropped", "Merged")] + [
            "Waits on a removed card",
            "Waits on a shelved ticket",
        ], text
        assert [r.rsplit(": needs ", 1)[1] for r in rows] == [
            "#1 (Parked)",
            "#3 (Backlog)",
            "#5 (Dropped)",
            "#11 (Merged)",
            "#13 (closed, not done)",
            "#17 (closed, not done)",
        ], rows


def test_the_usual_time_names_every_state_a_ticket_was_in():
    states = [{"state": s, "median_seconds": 3600} for s in contracts.ontology.default().states]
    line = digest.metrics({"done": [], "dropped": 0, "merge_rate": None, "states": states, "job_types": []})[-1]
    assert "in Ready 1 h 0 min" in line and "being built 1 h 0 min" in line and "about to be built" not in line, line


def test_a_failed_digest_comes_again():
    with Bot() as w:
        w.put(STATE.READY)
        w.ctx().event("factory-site.ticket.1", telemetry.STUCK, "a first event")
        w.until("wednesday", 9)
        w.discord.down = True
        assert [what for what, _ in w.tick(ALERTS).failed] == ["alerts.on_tick"]
        w.discord.down = False
        assert len(w.said()) == 1 and w.said() == []


def test_a_missed_day_is_in_the_next_digest():
    with Bot() as w:
        w.ctx().event("factory-site.ticket.1", telemetry.STUCK, "a first event")
        w.until("tuesday", 9)
        assert len(w.said()) == 1
        ticket = w.put(STATE.READY, title="Done on Tuesday")
        for to in (STATE.TAKEN, STATE.BUILDING, STATE.CHECKING, STATE.CI, STATE.MERGING, STATE.DONE):
            w.ctx().move(ticket, to, "on it goes")
        w.until("friday", 9)
        (text,) = w.said()
        assert "**Done from Tuesday " in text and " to Friday " in text and "[Done on Tuesday]" in text and "Parked" not in text, text
        w.until("tuesday", 9)  # Monday was missed, so its weekly part is here
        (text,) = w.said()
        assert "**Set aside (Parked):** none" in text and "**Last 7 days:**" in text, text


def test_no_digest_before_the_factory_has_done_anything():
    with Bot() as w:
        w.until("monday", 9)
        assert w.said() == []


def test_a_long_digest_is_cut_to_one_message():
    with Bot() as w:
        w.ctx().event("factory-site.ticket.1", telemetry.STUCK, "a first event")
        for _ in range(10):
            contracts.block(w.ctx(), w.put(STATE.CHECKING), REASON.NEEDS_DECISION, "A or B?")
        w.said()
        for n in range(30):
            w.put(STATE.PARKED, title=f"{n} " + "long_title " * 12)
        w.until("monday", 9)
        (text,) = w.said()
        assert len(text) <= digest.MAX and "**Set aside (Parked): 30**" in text, text
        assert text.count(": it needs a decision") == 10, text  # Parked is cut first
        listed = text.count("](<") - 10
        assert listed > 0 and f"- and {30 - listed} more on the board" in text and "**Claude:**" in text, text
        for n in range(25):
            w.put(STATE.BACKLOG, title=f"{n} an agent's own Idea", **{SOURCE_FIELD: SOURCE.AGENT_IN_WORK})
        w.until("monday", 9)
        (text,) = w.said()
        picks = lines_under(text, f"{digest.TO_PICK}: 25")
        assert len(text) <= digest.MAX and text.count(": it needs a decision") == 10 and 0 < len(picks) < 21, text  # these are cut next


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
