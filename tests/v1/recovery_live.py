"""Live recovery tests: a real loop, a real org, real GitHub. `tests/v1/recovery_live.sh <org> [check ...]`; without a name, the five of FIVE.

  config        a change of the settings on GitHub (`factory start`, then `factory pause`) applies at the next tick
  clears        a ticket whose cause is outside is tried again `max_auto_clears` times, then it stays Blocked (keeps-failing)
  human-move    a card a person may not move is put back at the next tick, with a comment
  killed-build  loop and builder are killed; the ticket is taken again once its lease has ended, not before
  dead-man      the loop stops, and healthchecks.io says so in the Discord channel for what waits for the owner
  claude-down   (only by name) Claude cannot be reached for two ticks or more: nothing is taken or blocked, one alert, then work goes on

Needs: macOS; a set-up org (`factory install`), paused, with no loop running and every card in Backlog, Parked, Done, Dropped or Merged;
`gh` signed in as an owner of it; the keychain items of the site config; for dead-man also the item DEAD_MAN and the bot's home.
Faults are made in front of the code, never in it: tests/v1/recovery_claude.py stands in for the `claude` program, a kill is `kill -9`, and
the card is moved with the owner's `gh` login. The dead-man ping is switched on here when the site config leaves it off; nothing in the
site config is changed but `paused`. Only a run with claude-down posts through the Discord bot; without it, alerts are in the loop's log.
Leaves: the org paused, no loop running, its test tickets closed as not planned (Dropped).
"""

import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from bot.core import load_config
from lib import notify, sandbox, wall
from lib.v1 import github
from lib.v1.control import board_fields, config, contracts, events, loop, site
from lib.v1.control.contracts import BLOCK_REASON, REASON, STATE, WORKER
from lib.v1.delivery import runner, session
from lib.v1.github import core, issues
from lib.v1.github.client import Client
from lib.v1.github.owner import OwnerCore

FIVE = ("config", "clears", "human-move", "killed-build", "dead-man")
DEAD_MAN = "agent-factory-healthchecks"  # the keychain item with the ping address, as in templates/v1/site-config.yaml
CHECK_DOWN = "“agent-factory-lab” is DOWN"  # what healthchecks.io writes about the check with that address
PINGED = "dead-man ping: 200"
IDLE = {None, STATE.BACKLOG, STATE.PARKED, STATE.DONE, STATE.DROPPED, STATE.MERGED}
TICK = re.compile(r"^\S+Z loop: (paused, no work done|\d+ items on the board|tick failed).*", re.MULTILINE)
NOTHING_WANTED = """### Problem

This ticket tests how the factory recovers. No work is wanted.

### How to reproduce

Run `tests/v1/recovery_live.sh` in agent-factory.

### Done when

- [ ] Nothing is changed (verify: command: `git diff --stat main` prints nothing)
"""


def say(text):
    print(f"{datetime.now(UTC):%H:%M:%SZ} {text}", flush=True)


def need(true, why):
    if not true:
        raise AssertionError(why)


def until(what, minutes, fn, every=5):
    """The first true answer of fn(). A call that the network lost is made again."""
    end = time.monotonic() + minutes * 60
    while time.monotonic() < end:
        with contextlib.suppress(OSError):
            if got := fn():
                return got
        time.sleep(every)
    raise AssertionError(f"not within {minutes} minutes: {what}")


class Lab:
    def __init__(self, org):
        self.org, self.site, self.started = org, site.Site(org), datetime.now(UTC)
        self.cfg = config.parse(self.site.fetch()[0])
        self.poll = self.cfg["poll_seconds"] / 60
        title = board_fields.spec()["title"]
        github.connect(self.site.core(self.cfg), org, title)
        self.person = Client(OwnerCore(), org, title)
        self.dir = Path(tempfile.mkdtemp(prefix="factory-recovery-"))
        self.log, self.proc, self.open, self.bot = self.dir / "loop.log", None, [], False
        self.log.touch()
        real = wall.claude_binary()
        self.fake = self.dir / "claude"
        self.fake.write_text(f"#!{sys.executable} -I\n{Path(__file__).with_name('recovery_claude.py').read_text(encoding='utf-8')}")
        self.fake.chmod(0o700)
        self.claude = {"claude": real, "path": wall.session_env(self.dir, real)["PATH"]}
        self.sessions()

    # what the test does

    def sessions(self, **roles):
        """What sessions that start from now on do, per role; a role not named works as usual."""
        tmp = self.dir / "plan.tmp"
        tmp.write_text(json.dumps({**self.claude, "roles": roles}), encoding="utf-8")
        tmp.replace(self.dir / "plan.json")

    def factory(self, *args):
        r = subprocess.run([sys.executable, "-I", str(ROOT / "bin" / "factory"), *args], check=False, capture_output=True, text=True)
        need(r.returncode == 0, f"factory {args[0]}: {r.stderr.strip()}")
        return r.stdout.strip()

    def start(self):
        env = {**os.environ, "FACTORY_CLAUDE": str(self.fake)}
        if not self.bot:
            env["FACTORY_BOT_HOME"] = str(self.dir / "no-bot")
        with open(self.log, "a", encoding="utf-8") as out:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).resolve()), self.org, "--loop"], env=env, stdout=out, stderr=subprocess.STDOUT
            )

    def stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc = None

    def ticket(self, title):
        path = self.dir / "ticket.md"
        path.write_text(NOTHING_WANTED, encoding="utf-8")
        item = self.factory("ticket", "file", self.org, "--title", title, "--type", "Fix", "--priority", "p0", "--size", "S", str(path))
        self.open.append(item)
        say(f"filed {item}: {self.url(item)}")
        return item

    def drop(self, item):
        issues.close(OwnerCore(), *self.ctx().issue(item), "not_planned")
        until(f"{item} is Dropped", 5 * self.poll, lambda: self.moves(item)[-1]["to"] == STATE.DROPPED)
        self.open.remove(item)

    # what the test sees

    def ctx(self):
        return contracts.Ctx(org=self.org, cfg=self.cfg, core=self.site.core(self.cfg), read_board=lambda: loop.board(self.site, self.cfg))

    def url(self, item):
        repo, number = self.ctx().issue(item)
        return f"https://github.com/{repo}/issues/{number}"

    def claim(self, item):
        return contracts.read_claim(self.ctx(), item)[1]

    def ticks(self):
        return [m[0] for m in TICK.finditer(self.log.read_text(encoding="utf-8"))]

    def next_tick(self, n=1):
        """Wait for n ticks and return the last one's line. Called right after a tick, so while the loop sleeps, the next one is the
        first that starts after what the test just did."""
        need(self.proc and self.proc.poll() is None, f"the loop has ended, see {self.log}")
        have = len(self.ticks())
        until(f"{n} ticks", n * (self.poll + 5), lambda: len(self.ticks()) >= have + n, every=1)
        return self.ticks()[-1]

    def events(self, item=None):
        """The events since this test began: an item's, or all."""
        found = [e for e in contracts.read_events(events.path())[0] if contracts.when(e["ts"]) >= self.started.replace(microsecond=0)]
        return [e for e in found if contracts.about_item(e) and contracts.key(e["item"]) == contracts.key(item)] if item else found

    def settings(self):
        return [e for e in self.events() if e["what"] == config.EVENT_WHAT]

    def moves(self, item):
        return [e for e in self.events(item) if e["from"] != e["to"]]

    def reached(self, item, frm, to, minutes):
        return until(
            f"{item}: {frm} to {to}", minutes, lambda: next((e for e in self.moves(item) if (e["from"], e["to"]) == (frm, to)), None)
        )

    def history(self, item):
        for e in self.events(item):
            say(f"  {e['ts'][11:19]} {e['from'] or '-'} -> {e['to'] or '-'} ({e['what']}): {e['why'][:200]}")

    def discord(self, words, since, author=None):
        """Links to the messages in the owner's channel since then that hold these words."""
        cfg = load_config()
        channels = notify.SiteChannels(cfg.token, cfg.guild, self.org, self.cfg["discord"])
        place, found = channels.places("needs_you")[0], []
        for m in channels._call("GET", f"/channels/{place}/messages?limit=50"):
            text = " ".join([m["content"], *(f"{e.get('title')} {e.get('description')}" for e in m["embeds"])])
            if datetime.fromisoformat(m["timestamp"]) >= since and words in text and author in (None, m["author"]["username"]):
                found.append(f"{m['timestamp'][11:19]} https://discord.com/channels/{cfg.guild}/{place}/{m['id']}")
        return found[::-1]


# ---- the checks: each returns the line for its PASS ----


def check_config(lab):
    need(lab.next_tick().split(": ", 1)[1].startswith("paused"), "the loop did not begin paused")
    had = len(lab.settings())
    lab.factory("start", lab.org)
    line = lab.next_tick()
    need("items on the board" in line, f"started, but the next tick says: {line}")
    lab.factory("pause", lab.org)
    paused = lab.next_tick()
    need("paused" in paused, f"paused, but the next tick says: {paused}")
    lab.factory("start", lab.org)
    lab.next_tick()
    need((n := len(lab.settings()) - had) == 3, f"3 changes of the settings wrote {n} events")
    return f"`paused` changed on GitHub, obeyed at the next tick, one event for each change: {line} / {paused}"


def check_clears(lab):
    most = lab.cfg["max_auto_clears"]
    lab.sessions(builder="unreachable")
    item = lab.ticket("Recovery test, no work wanted: every build fails")
    until(
        f"{item} is given up",
        (most + 1) * 12 * lab.poll,
        lambda: next((e for e in lab.events(item) if e["what"] == "reason-changed"), None),
    )
    lab.next_tick(3)
    lab.history(item)
    cleared = [e for e in lab.moves(item) if (e["from"], e["to"]) == (STATE.BLOCKED, STATE.READY)]
    need(len(cleared) == most, f"cleared {len(cleared)} times, not {most}")
    got = lab.ctx().fields(item)
    need((got["Status"], got[BLOCK_REASON]) == (STATE.BLOCKED, REASON.KEEPS_FAILING), f"it ended as {got}")
    lab.sessions()
    lab.drop(item)
    return f"{lab.url(item)}: cleared {most} times (max_auto_clears), then Blocked, {REASON.KEEPS_FAILING}, and left alone for 3 ticks"


def at_work(lab):
    """A ticket in Building whose session works for ever, with the loop between two ticks."""
    lab.sessions(builder="hang")
    item = lab.ticket("Recovery test, no work wanted: a build that does not end")
    lab.reached(item, STATE.TAKEN, STATE.BUILDING, 6 * lab.poll)
    lab.next_tick()
    return item


def check_human_move(lab):
    item = at_work(lab)
    since = datetime.now(UTC)
    lab.person.set_fields(item, {"Status": STATE.READY})
    say(f"moved {item} from Building to Ready with the owner's login")
    lab.next_tick()
    undone = [e for e in lab.events(item) if e["what"] == contracts.REVERT]
    need(len(undone) == 1, f"undone {len(undone)} times")
    need(lab.ctx().gh.get_fields(item)["Status"] == STATE.BUILDING, "the card is not back in Building")
    said = issues.comments(lab.ctx().core, *lab.ctx().issue(item))[-1]
    need(
        "moved this card back to Building" in said["body"] and contracts.when(said["created_at"]) >= since.replace(microsecond=0),
        said["body"],
    )
    lab.history(item)
    lab.drop(item)
    return f'{said["html_url"]}: back in Building at the next tick. "{said["body"]}"'


def check_killed_build(lab):
    item = at_work(lab)
    before = lab.claim(item)
    pid = before["session"]["pid"]
    lab.stop()
    killed = [pid, *session._below(pid)]  # the process that looks after the session, the builder, and what they started
    need(len(killed) > 1, "no builder was running")
    session._kill(killed)
    until("they are gone", 1, lambda: not sandbox._ps_table().keys() & set(killed), every=1)
    say(
        f"killed the loop and the {len(killed)} processes of the builder session; the lease of run {before['run_id']} ends {before['lease_until']}"
    )
    lab.sessions(builder="blocked")  # the next build ends at once
    lab.start()
    back = lab.reached(item, STATE.BUILDING, STATE.READY, lab.cfg["limits_seconds"]["lease"] / 60 + 5 * lab.poll)
    need(contracts.when(back["ts"]) >= contracts.when(before["lease_until"]), f"let go at {back['ts']}, before the lease ended")
    until("it is taken again", 5 * lab.poll, lambda: [e["to"] for e in lab.moves(item)].count(STATE.TAKEN) == 2)
    after = lab.claim(item)
    need(after["run_id"] != before["run_id"] and after["branch"] == before["branch"], f"the claim is {after}")
    lab.reached(item, STATE.BUILDING, STATE.BLOCKED, 8 * lab.poll)
    lab.history(item)
    lab.drop(item)
    return f"{lab.url(item)}: lease until {before['lease_until']}, back in Ready {back['ts']}, taken again as run {after['run_id']}, same branch"


def check_dead_man(lab):
    lab.factory("pause", lab.org)
    lab.next_tick(2)
    pings = re.findall(r"dead-man ping.*", lab.log.read_text(encoding="utf-8"))
    need(pings and pings[-1] == PINGED, f"the last ping: {pings[-1:]}, see {lab.log}")
    lab.stop()
    stopped = datetime.now(UTC)
    say("stopped the loop; waiting for healthchecks.io")
    alert = until("an alert of healthchecks.io", 40, lambda: lab.discord(CHECK_DOWN, stopped, "Healthchecks.io"), every=30)
    return f"loop stopped {stopped:%H:%M:%SZ}, alert {alert[0]}"


def check_claude_down(lab):
    """An Idea meets the outage first, because an Idea cannot be Blocked."""
    last = contracts.last_outage(lab.ctx())
    need(last is None or last.works, "an earlier outage has not ended (`clears` makes one): run this check without it")
    lab.started = datetime.now(UTC)  # what other checks did is not counted
    lab.sessions(**dict.fromkeys(("builder", "checker", "shaper", "triager", "researcher"), "unreachable"))
    what, why = "Nothing: this Idea tests how the factory waits while Claude cannot be reached.", "It is closed after the test."
    scores = ("--impact", "2", "--confidence", "medium", "--size", "M")  # between the bars: it ends in Backlog
    idea = lab.factory("idea", "file", lab.org, "--title", "Recovery test, no work wanted: an Idea to score", "--what", what, "--why", why, *scores,
                       "--target-repo", lab.cfg["enabled_repos"][0])  # fmt: skip
    lab.open.append(idea)

    def login(what):
        return [e for e in lab.events() if e["item"] == contracts.LOGIN and e["what"] == what]

    until("a session has failed", 8 * lab.poll, lambda: login(contracts.CLAUDE_DOWN))
    item = lab.ticket("Recovery test, no work wanted: filed while Claude is down")
    until("the owner is told", 6 * lab.poll, lambda: login(contracts.TOLD_DOWN))
    lab.next_tick(3)
    got = lab.ctx().gh.get_fields(item)
    need(got["Status"] == STATE.READY and not got.get(WORKER), f"while Claude was down {item} became {got}")
    stopped = [e for e in lab.events() if e["to"] in (STATE.TAKEN, STATE.BLOCKED)]
    need(not stopped, f"while Claude was down: {stopped}")
    lab.sessions(builder="hang")
    wait = contracts.outage_wait(lab.ctx())
    say(f"Claude can be reached again; the factory asks it every {wait}")
    taken = lab.reached(item, STATE.READY, STATE.TAKEN, wait / timedelta(minutes=1) + 8 * lab.poll)
    works = until("the owner is told that Claude works again", 20 * lab.poll, lambda: login(contracts.TOLD_WORKS))
    for e in lab.events():
        if e["item"] == contracts.LOGIN:
            say(f"  {e['ts'][11:19]} {e['what']}: {e['why'][:150]}")
    need(len(login(contracts.TOLD_DOWN)) == len(works) == 1, "more than one alert")
    down, up = (lab.discord(words, lab.started) for words in ("No answer from Claude", "Claude works again"))
    need((len(down), len(up)) == (1, 1), f"on Discord: {down} and {up}")
    until("the Idea is scored", 5 * lab.poll, lambda: lab.moves(idea)[-1]["to"] == STATE.BACKLOG)
    lab.drop(idea)
    lab.drop(item)
    first = login(contracts.CLAUDE_DOWN)[0]["ts"][11:19]
    return (
        f"down {first}, nothing taken or blocked until {taken['ts'][11:19]}, then {lab.url(item)} was taken; alerts {down[0]} and {up[0]}"
    )


CHECKS = {"config": check_config, "clears": check_clears, "human-move": check_human_move, "killed-build": check_killed_build,
          "claude-down": check_claude_down, "dead-man": check_dead_man}  # in the order they run: dead-man stops the loop  # fmt: skip


def finish(lab):
    """Leave the org paused, with no loop and no session. Test tickets that are still open are named."""
    with contextlib.suppress(AssertionError):
        lab.factory("pause", lab.org)
    lab.stop()
    for item in lab.open:
        if (claim := lab.claim(item)) and claim["session"]:
            runner.stop_session(lab.ctx(), claim["session"])
    if lab.open:
        say(f"left open: {', '.join(lab.url(i) for i in lab.open)}")
    say(f"the loop's log: {lab.log}")


def go_on(lab):
    """After a check that failed: a running loop, not paused, and none of its tickets left for the next check to meet."""
    lab.sessions()
    if not (lab.proc and lab.proc.poll() is None):
        lab.start()
    lab.factory("start", lab.org)
    for item in list(lab.open):
        lab.drop(item)


def ready(lab):
    need(loop.running(lab.org) is None, "a loop runs for this org: stop it first (`factory service stop`)")
    need(lab.cfg["paused"], "the org is not paused")
    busy = [f"{c.name} ({c.status})" for c in lab.ctx().board() if c.status not in IDLE]
    need(not busy, f"the board has items the loop would work on: {', '.join(busy)}")


def run_loop(org):
    """`factory run`, with the dead-man ping on when the site config leaves it off, and each answer to it in the log."""

    def told(*args):
        answer = core.urllib_transport(*args)
        loop.log(f"dead-man ping: {answer[0]}")
        return answer

    def ping(cfg):
        loop.ping({**cfg, "dead_man_keychain_item": cfg["dead_man_keychain_item"] or DEAD_MAN}, transport=told)

    return loop.run(org, ping=ping)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("org")
    p.add_argument("checks", nargs="*", metavar="check", help=f"default: {' '.join(FIVE)}")
    p.add_argument("--loop", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.loop:
        return run_loop(a.org)
    if unknown := [c for c in a.checks if c not in CHECKS]:
        p.error(f"no check named {unknown[0]}")
    wanted, lab, failed = [c for c in CHECKS if c in (a.checks or FIVE)], Lab(a.org), 0
    ready(lab)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so that `finish` runs
    say(f"{a.org}: {', '.join(wanted)}; the loop's log: {lab.log}")
    try:
        lab.bot = "claude-down" in wanted
        lab.start()
        if "config" not in wanted:
            lab.factory("start", lab.org)
        for name in wanted:
            try:
                got = CHECKS[name](lab)
                say(f"PASS {name}: {got}")
            except Exception as e:  # noqa: BLE001 the other checks still say something
                failed += 1
                say(f"FAIL {name}: {type(e).__name__}: {e}")
                go_on(lab)
    finally:
        finish(lab)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
