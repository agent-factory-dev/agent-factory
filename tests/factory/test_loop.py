"""v1 loop tests. Run: `tests/run-all.sh --noclaude v1_loop` (tests/test_v1_loop.sh runs this file as a script)."""

import base64
import contextlib
import io
import json
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
import github
from control import loop, ontology, service, site
from control.board_fields import spec
from github import fields, issues, projects
from github.core import GHError
from tests.factory.fakegh.core import CFG, make_core

ORG = "lab"
TEMPLATE = (ROOT / "templates" / "site-config.yaml").read_text()


def edited(old, new, text=TEMPLATE):
    assert old in text, old
    return text.replace(old, new, 1)


@contextlib.contextmanager
def factory_home():
    old = os.environ.get("AGENT_FACTORY_HOME")
    with tempfile.TemporaryDirectory() as d:
        os.environ["AGENT_FACTORY_HOME"] = d
        try:
            yield Path(d)
        finally:
            os.environ.pop("AGENT_FACTORY_HOME")
            if old is not None:
                os.environ["AGENT_FACTORY_HOME"] = old


class Work:
    """The site repo's config file on a FakeServer, plus a Site that reads it."""

    def __init__(self, home, text=TEMPLATE):
        self.core, self.server, _, _ = make_core()
        self.text, self.commits, self.signins = text, [], []
        self.events_file = home / "events" / "v1.jsonl"
        path = f"/repos/{ORG}/factory-site/contents/factory/config.yaml"
        self.server.route("GET", path, lambda srv, m, body, q, h: (200, self.blob()))
        self.server.route("PUT", path, self.put)
        self.conflicts = 0
        self.make_core_error = None
        self.seeds = 0
        self.site = self.new_site()
        if not self.site.copy.is_file():  # this Mac is set up for the org, as `factory install` leaves it
            self.site.keep(text)

    def new_site(self):
        def make(settings):
            if self.make_core_error:
                raise self.make_core_error
            self.signins.append(settings["identity"])
            return self.core

        def seed(org):
            self.seeds += 1
            return self.text

        return site.Site(ORG, make_core=make, seed=seed)  # events go to the home of the test

    def sha(self):
        return f"sha-{hash(self.text)}"

    def blob(self):
        return {"content": base64.encodebytes(self.text.encode()).decode(), "sha": self.sha()}

    def put(self, srv, m, body, q, h):
        if self.conflicts:
            self.conflicts -= 1
            self.text += "# someone else's commit\n"
        if body["sha"] != self.sha():
            return 409, {"message": "does not match"}
        self.text = base64.b64decode(body["content"]).decode()
        self.commits.append(body["message"])
        return 200, {}

    def events(self):
        return [json.loads(x) for x in self.events_file.read_text().splitlines()] if self.events_file.exists() else []

    def make_board(self, *cards):
        """A board titled as the ontology says; cards are (issue type, Status or None)."""
        pid = projects.create(self.core, ORG, spec()["title"])["id"]
        f = next(f for f in fields.list_project_fields(self.core, pid) if f["name"] == "Status")
        f = fields.set_options(self.core, pid, f["id"], list(ontology.default().states))
        marker = fields.create_project_field(self.core, pid, "Code status", "TEXT")
        for kind, status in cards:
            issue = issues.create(self.core, f"{ORG}/factory-site", "x", "", issue_type=kind)
            item = projects.add_item(self.core, pid, issue["node_id"])
            if status:
                fields.set_item_value(self.core, pid, item, f, status)
                fields.set_item_value(self.core, pid, item, marker, status)  # code put it there, not a human
        return pid


def stage(*handles, run):
    return {"s": types.SimpleNamespace(handles=list(handles), run=lambda ctx, item: run(item))}


def quiet(fn, *a, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = fn(*a, **k)
    return got, out.getvalue()


def test_tick_calls_the_stage_of_each_items_status_and_pings():
    with factory_home() as h:
        w = Work(h)
        w.make_board(("Fix", "Ready"), ("Idea", "Inbox"), ("Fix", None), ("Research", "Building"))
        seen, pings = [], []
        did = loop.tick(w.site, stage("Ready", "Inbox", run=seen.append), ping=pings.append)
        assert seen == ["factory-site.ticket.1", "factory-site.idea.2"], seen
        assert did == "4 items on the board, 2 stage calls, 0 failed" and len(pings) == 1, did


def test_one_failing_item_does_not_stop_the_others():
    with factory_home() as h:
        w = Work(h)
        w.make_board(("Fix", "Ready"), ("Fix", "Ready"))
        seen = []

        def run(item):
            seen.append(item)
            if len(seen) == 1:
                raise ValueError("broken item")

        did, out = quiet(loop.tick, w.site, stage("Ready", run=run), ping=lambda cfg: None)
        assert len(seen) == 2 and did.endswith("2 stage calls, 1 failed") and "broken item" in out


def test_ctx_and_hooks_at_start_every_tick_and_while_paused():
    with factory_home() as h:
        w = Work(h)
        w.make_board(("Fix", "Ready"))
        seen = []
        hook = types.SimpleNamespace(
            on_start=lambda ctx: seen.append("start"), on_tick=lambda ctx: seen.append((ctx.core, ctx.org, ctx.cfg["workers"]))
        )
        beat = types.SimpleNamespace(when_paused=True, on_tick=lambda ctx: seen.append("beat"))
        bad = types.SimpleNamespace(on_tick=lambda ctx: 1 / 0)
        found = {"bad": bad, "beat": beat, "hook": hook, **stage("Ready", run=seen.append)}
        texts = [TEMPLATE, TEMPLATE, edited("paused: false", "paused: true")]

        def sleep(seconds):
            if not texts:
                raise KeyboardInterrupt
            w.text = texts.pop(0)

        with contextlib.suppress(KeyboardInterrupt):
            quiet(loop.run, ORG, site_=w.site, found=found, ping=lambda cfg: None, sleep=sleep)
        work = ["beat", (w.core, ORG, 1), "factory-site.ticket.1"]
        assert seen == ["start", *work, *work, *work, "beat"], seen
        assert (
            github.client().core is w.core and github.client().get_fields("factory-site.ticket.1")["Status"] == "Ready"
        )  # the real client


def test_on_start_runs_once_even_when_the_first_ticks_fail_and_every_error_is_logged():
    with factory_home() as h:
        w = Work(h)
        starts, waits = [], []
        hook = types.SimpleNamespace(on_start=lambda ctx: starts.append(1), on_tick=lambda ctx: 1 / 0)

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                raise KeyboardInterrupt

        out = io.StringIO()
        with contextlib.suppress(KeyboardInterrupt), contextlib.redirect_stdout(out):
            loop.run(ORG, site_=w.site, found={"hook": hook}, ping=lambda cfg: None, sleep=sleep)  # no board at all
        assert starts == [1] and out.getvalue().count("hook.on_tick: ZeroDivisionError") == 3


def test_cards_of_other_repos_are_left_alone():
    with factory_home() as h:
        w = Work(h)
        pid = w.make_board(("Fix", "Ready"))
        for repo in (f"{ORG}/linkcheck", "someone-else/factory-site"):
            projects.add_item(w.core, pid, issues.create(w.core, repo, "x", "")["node_id"])
        assert [c.name for c in loop.board(w.site, w.site.read())] == ["factory-site.ticket.1"]


def test_a_kill_while_the_config_is_kept_never_loses_the_event():
    with factory_home() as h:
        w = Work(h)
        w.site.read()
        w.text = edited("poll_seconds: 300", "poll_seconds: 60")
        orig, Path.replace = Path.replace, lambda self, to: (_ for _ in ()).throw(KeyboardInterrupt)
        try:
            with contextlib.suppress(KeyboardInterrupt):
                w.site.read()
        finally:
            Path.replace = orig
        w.new_site().read()
        w.new_site().read()
        got = [(e["what"], e["to"]) for e in w.events()]
        assert len(got) == 2 and len(set(got)) == 1, got  # told again, not lost; then quiet


def test_install_stops_when_the_sign_in_does_not_work():
    with factory_home() as h:
        os.environ["FACTORY_LAUNCHAGENTS_DIR"] = str(h / "agents")
        orig, seed = site.Site.fetch, site.Site.reseed
        tries = []

        def fetch(self):
            tries.append(1)
            raise GHError(401, "Bad credentials")

        site.Site.fetch, site.Site.reseed = fetch, lambda self: None
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                rc = service.command("service install", lambda org, o: service.install(org), [ORG])
        finally:
            site.Site.fetch, site.Site.reseed = orig, seed
            os.environ.pop("FACTORY_LAUNCHAGENTS_DIR")
        assert rc == 1 and "Bad credentials" in err.getvalue() and len(tries) == 2 and not (h / "agents").exists()


def test_pause_and_start_commit_to_work_and_the_next_tick_obeys():
    with factory_home() as h:
        w = Work(h)
        w.make_board(("Fix", "Ready"))
        seen, pings = [], []
        go = lambda: loop.tick(w.site, stage("Ready", run=seen.append), ping=pings.append)
        go()
        cli = w.new_site()  # `factory pause` is another process: its own Site
        assert service.set_paused(ORG, True, cli).startswith("Paused. ") and w.commits == ["factory pause"]
        assert w.text == edited("paused: false", "paused: true")  # only that value changed, comments kept
        assert go() == "paused, no work done, 0 failed" and len(seen) == 1 and len(pings) == 2
        assert "already" in service.set_paused(ORG, True, cli) and len(w.commits) == 1
        w.conflicts = 1  # someone commits between our read and our write
        service.set_paused(ORG, False, cli)
        assert "paused: false" in w.text and "someone else" in w.text and w.commits[1:] == ["factory start"]
        go()
        assert len(seen) == 2


def test_config_change_is_picked_up_next_tick_with_one_event():
    with factory_home() as h:
        w = Work(h)
        w.make_board()
        go = lambda s=w.site: loop.tick(s, {}, ping=lambda cfg: None)
        go()
        go()
        assert w.events() == []
        w.text = edited("poll_seconds: 300", "poll_seconds: 60")
        go()
        go()
        assert [e["what"] for e in w.events()] == ["config-changed"]
        assert w.site.last_good()["poll_seconds"] == 60


def test_change_while_the_loop_was_down_is_seen_at_the_next_start():
    with factory_home() as h:
        script = (
            f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
            "from tests.factory.test_loop import *\n"
            "w = Work(Path(sys.argv[1]), edited('poll_seconds: 300', 'poll_seconds: ' + sys.argv[2]))\n"
            "w.make_board(); loop.tick(w.site, {}, ping=lambda cfg: None); print(len(w.events()), w.seeds)\n"
        )
        got = [
            subprocess.run([sys.executable, "-c", script, str(h), n], check=True, capture_output=True, text=True).stdout.split()
            for n in ("300", "300", "60")
        ]
        assert got == [["0", "0"], ["0", "0"], ["1", "0"]], got  # events so far, gh reads: no start needs gh


def test_bad_config_does_no_work_no_ping_and_the_loop_lives_on():
    with factory_home() as h:
        w = Work(h)
        w.make_board(("Fix", "Ready"))
        loop.tick(w.site, {}, ping=lambda cfg: None)
        good, w.text = w.text, edited("workers: 1", "workers: many")
        seen, pings = [], []

        def sleep(seconds):
            assert seconds == 300  # the last good config's
            if len(seen):
                raise KeyboardInterrupt
            w.text = good

        with contextlib.suppress(KeyboardInterrupt):
            quiet(loop.run, ORG, site_=w.site, found=stage("Ready", run=seen.append), ping=pings.append, sleep=sleep)
        assert len(seen) == 1 and len(pings) == 1  # nothing in the bad tick, work again in the next
        assert w.events() == []


def test_missing_board_fails_the_tick_and_says_how_to_make_it():
    with factory_home() as h:
        w = Work(h)
        rc, out = quiet(loop.run, ORG, once=True, site_=w.site, found={}, ping=lambda cfg: None)
        assert rc == 1 and "factory board build lab" in out, out


def test_sign_in_follows_the_config_and_keeps_one_client_while_it_is_the_same():
    with factory_home() as h:
        w = Work(h)
        w.make_board()
        go = lambda: loop.tick(w.site, {}, ping=lambda cfg: None)
        go()
        go()
        assert w.signins == ["machine-user"]
        w.text = edited("identity: machine-user", "identity: app")
        rc, out = quiet(loop.run, ORG, once=True, site_=w.site, found={}, ping=lambda cfg: None)
        assert rc == 1 and "app_id" in out  # app without its ids: a clear error
        w.text = edited("app_id: null", "app_id: 1", edited("installation_id: null", "installation_id: 2", w.text))
        w.make_core_error = GHError(401, "Bad credentials")  # ids that do not work: the old sign-in stays in use
        rc, out = quiet(loop.run, ORG, once=True, site_=w.site, found={}, ping=lambda cfg: None)
        assert rc == 1 and "Bad credentials" in out and "identity: machine-user" in w.site.copy.read_text()
        w.make_core_error = None
        go()  # repaired: read with the old sign-in, tried once, then kept
        assert w.signins == ["machine-user", "app", "app"] and "identity: app " in w.site.copy.read_text()


def test_ping_uses_the_keychain_url_and_never_shows_it():
    calls = []
    cfg = {"dead_man_keychain_item": "item"}

    def boom(*a):
        raise ValueError("https://ping.test/secret")

    loop.ping(cfg, keychain=lambda name: "https://ping.test/secret", transport=lambda *a: calls.append(a) or (200, {}, b""))
    assert calls == [("GET", "https://ping.test/secret", {}, None)]
    loop.ping({"dead_man_keychain_item": None}, keychain=boom, transport=boom)
    _, out = quiet(loop.ping, cfg, keychain=lambda name: "x", transport=boom)
    assert "ValueError" in out and "secret" not in out


# A loop in its own process, over a board kept in a file: item.status_writes is what GitHub would hold after a kill.
DRIVER = f"""
import json, os, signal, sys, types
sys.path.insert(0, {str(ROOT)!r})
import github
from control import contracts, events, loop, pipeline, status
from github import issues
from tests.factory.fakegh import FakeGH
board, kill_at = sys.argv[1], sys.argv[2]
class FileGH(FakeGH):
    def set_fields(self, item, fields):
        for f, v in fields.items():  # one by one, as GitHub takes them
            super().set_fields(item, {{f: v}})
            with open(board, "w") as out: json.dump(self.items, out)
            if kill_at == f + " of " + item: os.kill(os.getpid(), signal.SIGKILL)
write = events.write
def logged(item, *a):
    write(item, *a)
    if kill_at == "event of " + item: os.kill(os.getpid(), signal.SIGKILL)
events.write = logged
issues.get = lambda *a: {{"state": "open", "state_reason": None}}
github.use(FileGH(json.load(open(board))))
github.connect = lambda *a: None  # keep the file-backed client
loop.board = lambda s, cfg: [contracts.BoardItem(i, dict(f)) for i, f in github.client().items.items()]
class Site:
    org = "lab"
    def core(self, cfg): return None
    def read(self): return {{"paused": False, "dead_man_keychain_item": None, "poll_seconds": 60}}
    last_good = read
def take(ctx, item):
    if kill_at == "before " + item: os.kill(os.getpid(), signal.SIGKILL)
    status.set_status(item, "Taken", "test")
    if kill_at == "after " + item: os.kill(os.getpid(), signal.SIGKILL)
once = kill_at != "stay"
sys.exit(loop.run("lab", once=once, site_=Site(), found={{"moves": pipeline.discover()["moves"], "s": types.SimpleNamespace(handles=["Ready"], run=take)}}))
"""


def drive(board, kill_at):
    return subprocess.run([sys.executable, "-c", DRIVER, str(board), kill_at], check=False, capture_output=True, text=True, timeout=60)


def test_kill_mid_tick_and_restart_loses_and_repeats_nothing():
    places = ("before", "Status of", "Code status of", "Since of", "event of", "after")
    for kill_at in (f"{place} b.ticket.2" for place in places):
        with factory_home() as h:
            board = h / "board.json"
            names = [f"b.ticket.{n}" for n in (1, 2, 3)]
            board.write_text(json.dumps({n: {"Status": "Ready", "Code status": "Ready"} for n in names}))
            assert drive(board, kill_at).returncode == -signal.SIGKILL
            assert [f["Status"] for f in json.loads(board.read_text()).values()].count("Ready") in (1, 2)  # it died half-way
            r = drive(board, "never")
            assert r.returncode == 0, r.stdout + r.stderr  # the dead loop's lock is free
            assert {f["Status"] for f in json.loads(board.read_text()).values()} == {"Taken"}
            moved = [json.loads(x)["item"] for x in (h / "events" / "v1.jsonl").read_text().splitlines()]
            assert sorted(moved) == names, moved  # each moved once


def test_a_second_run_exits_at_once_and_status_sees_the_first():
    with factory_home() as h:
        assert loop.running(ORG) is None
        board = h / "board.json"
        board.write_text("{}")
        first = subprocess.Popen(
            [sys.executable, "-c", DRIVER, str(board), "stay"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        try:
            for line in first.stdout:
                if "items on the board" in line:
                    break
            t = time.time()
            r = drive(board, "never")
            assert r.returncode == 1 and "another loop is running" in r.stdout and time.time() - t < 20
            note = {}
            for _ in range(50):  # the note is written just after the log line
                note = loop.running(ORG)
                if "0 items" in note.get("did", ""):
                    break
                time.sleep(0.1)
            assert note["did"].startswith("0 items") and note["at"], note
        finally:
            first.kill()
            first.wait()
            first.stdout.close()
        assert loop.running(ORG) is None  # the OS freed the lock


def test_status_shows_the_config_on_github_and_changes_nothing():
    with factory_home() as h:
        w = Work(h)
        w.make_board(("Fix", "Ready"), ("Fix", "Ready"), ("Idea", "Inbox"))
        w.site.read()
        before = w.site.copy.read_text()
        w.text = edited("paused: false", "paused: true")
        orig, service.launchctl = service.launchctl, lambda *a: types.SimpleNamespace(returncode=1, stdout="", stderr="")
        try:
            text = "\n".join(service.status(ORG, w.new_site()))
        finally:
            service.launchctl = orig
        assert "paused: true" in text and "not running" in text and "Ready 2, Inbox 1" in text and "not loaded" in text, text
        assert w.site.copy.read_text() == before and w.events() == []  # the loop's to notice, not status's
        assert "drop " not in text
        (h / "drop").mkdir(exist_ok=True)
        for name, org in (("a", "elsewhere"), ("b", "elsewhere"), ("c", ORG.upper()), ("d", None)):
            (h / "drop" / f"{name}.json").write_text(json.dumps({"org": org}))
        assert service._left_for_others(ORG) == "elsewhere 2"


def test_org_comes_from_the_arguments_or_the_only_known_one():
    with factory_home() as h:
        assert site.org_from("lab") == "lab"
        for bad in (None, "../x"):
            try:
                site.org_from(bad)
                raise AssertionError(bad)
            except site.SiteError:
                pass
        Work(h).site.last_good()
        assert site.org_from() == ORG


def test_service_install_writes_a_plist_that_keeps_the_loop_alive():
    with factory_home() as h:
        calls = []
        os.environ["FACTORY_LAUNCHAGENTS_DIR"] = str(h / "agents & co")
        origs = service.launchctl, site.gh_read, site.Site.__init__.__defaults__
        loaded, stuck = [], []

        def launchctl(verb, *a):
            calls.append(verb)
            if verb == "bootstrap":
                loaded.append(1)
            if verb == "bootout" and not stuck:
                loaded.clear()
            out = "\tstate = running\n\tpid = 7\n\t\tstate = active\n"
            return types.SimpleNamespace(returncode=int(verb == "print" and not loaded), stdout=out, stderr="")

        service.launchctl = launchctl
        fetch, site.Site.fetch = site.Site.fetch, lambda self: self.last_good() and (TEMPLATE, "sha")
        site.Site.__init__.__defaults__ = (origs[2][0], lambda org: TEMPLATE, None)
        try:
            site.Site(ORG).keep(TEMPLATE)  # as `factory install` leaves it
            quiet(service.install, ORG)
            pl = plistlib.loads((h / "agents & co" / "com.agent-factory.loop.plist").read_bytes())
            assert pl["RunAtLoad"] is True and pl["KeepAlive"] is True
            head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
            code = h / "v1" / "service" / f"agent-factory-{head[:12]}"
            assert pl["ProgramArguments"][1:] == ["-I", str(code / "bin" / "factory"), "run", ORG]
            ran = subprocess.run([*pl["ProgramArguments"][:3], "--help"], check=False, capture_output=True, text=True, cwd=h)
            assert ran.returncode == 0 and "service" in ran.stdout, ran  # it needs nothing of this checkout
            assert pl["EnvironmentVariables"]["AGENT_FACTORY_HOME"] == str(h)
            assert calls == ["enable", "bootout", "print", "bootstrap"]
            assert service.service_state() == (True, "loaded: state = running, pid = 7")
            assert quiet(service.stop)[0] == 0 and calls[-3:] == ["disable", "bootout", "print"]
            assert service.service_state()[0] is False
            loaded.append(1)
            stuck.append(1)
            nap, time.sleep = time.sleep, lambda s: None
            try:
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    rc = service.stop()
            finally:
                time.sleep = nap
            assert rc == 1 and "did not unload" in err.getvalue()
        finally:
            service.launchctl, _, site.Site.__init__.__defaults__ = origs
            os.environ.pop("FACTORY_LAUNCHAGENTS_DIR")
            site.Site.fetch = fetch


def test_no_command_signs_in_for_an_org_without_a_site():
    with factory_home() as h:
        w = Work(h)
        w.site.copy.unlink()
        site_ = w.new_site()
        orig = service.launchctl, site.Site.__init__.__defaults__
        service.launchctl = lambda *a: types.SimpleNamespace(returncode=1, stdout="", stderr="")
        site.Site.__init__.__defaults__ = (site_.make_core, site_.seed, None)  # `install` makes a Site of its own
        try:
            for act in (
                site_.last_good,
                site_.core,
                site_.read,
                lambda: service.set_paused(ORG, True, site_),
                lambda: service.install(ORG),
            ):
                try:
                    act()
                    raise AssertionError(act)
                except site.SiteError as e:
                    assert f"bin/factory install {ORG}" in str(e), e
            assert "cannot be read: this Mac has no site" in "\n".join(service.status(ORG, site_))
        finally:
            service.launchctl, site.Site.__init__.__defaults__ = orig
        assert w.seeds == 0 and w.signins == [] and not w.site.copy.exists()


def test_the_service_runs_the_files_of_a_named_commit_and_no_worktree():
    with factory_home() as h:
        repo = h / "session-worktree"
        (repo / "bin").mkdir(parents=True)

        def git(*args):
            who = ["-c", "user.name=a", "-c", "user.email=a@b", "-c", "commit.gpgsign=false"]
            return subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True, text=True).stdout.strip()

        def commit(text):
            (repo / "bin" / "factory").write_text(text)
            git("add", "-A")
            git("commit", "-q", "-m", text)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        first, second = commit("one"), commit("two")
        root, service.ROOT = service.ROOT, repo.resolve()
        try:
            named, latest = service.code_of(first[:8]), service.code_of()
            (repo / "bin" / "factory").write_text("not committed")
            assert service.code_of() == latest and service.code_of(first) == named  # made once
            assert [(p / "bin" / "factory").read_text() for p in (named, latest)] == ["one", "two"]
            assert [p.name for p in (named, latest)] == [f"agent-factory-{sha[:12]}" for sha in (first, second)]
            assert named.parent == h / "v1" / "service" and len(list(named.parent.iterdir())) == 2
            for bad in ("no-such-commit", "--help"):
                try:
                    service.code_of(bad)
                    raise AssertionError(bad)
                except site.SiteError:
                    pass
            service.ROOT = latest.resolve()  # `service install` run from the copy itself: there is no git there
            assert service.code_of() == service.ROOT
        finally:
            service.ROOT = root


def test_the_mac_is_kept_awake_while_the_loop_runs_and_is_not_paused():
    with factory_home() as h:
        w = Work(h)
        w.make_board()
        held, texts = [], [edited("paused: false", "paused: true"), TEMPLATE]

        def sleep(seconds):
            if not texts:
                raise KeyboardInterrupt
            w.text = texts.pop(0)

        with contextlib.suppress(KeyboardInterrupt):
            quiet(loop.run, ORG, site_=w.site, found={}, ping=lambda cfg: None, sleep=sleep, awake=held.append)
        assert held == [True, False, True], held

        said, orig = h / "said", loop.CAFFEINATE
        loop.CAFFEINATE = str(h / "caffeinate")
        try:
            awake = loop.KeepAwake()
            awake(True)
            assert awake.held is None  # not a Mac: nothing to call
            Path(loop.CAFFEINATE).write_text(f'#!/bin/sh\necho "$@" >> "{said}"\nexec sleep 60\n')
            Path(loop.CAFFEINATE).chmod(0o755)
            awake(True)
            first = awake.held
            awake(True)
            assert awake.held is first and first.poll() is None  # one at a time
            end = time.monotonic() + 10
            while not (said.exists() and said.read_text()) and time.monotonic() < end:
                time.sleep(0.02)
            assert said.read_text() == f"-i -w {os.getpid()}\n"  # no idle sleep, and only while this process lives
            awake(False)
            assert first.poll() is not None
            awake(False)
            awake(True)
            assert awake.held is not first and awake.held.poll() is None
            awake(False)
        finally:
            loop.CAFFEINATE = orig


def test_help_and_unknown_flags_run_nothing():
    from control import cli

    ran = []
    origs = service.set_paused, service.stop, service.install, loop.run
    service.set_paused = service.stop = service.install = loop.run = lambda *a, **k: ran.append(a) or 0
    try:
        for argv in (["pause", "-h"], ["start", "--help"], ["run", "--onc"], ["pause", "a", "b"], ["service", "install", "--help"]):
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                try:
                    cli.main(argv)
                    raise AssertionError(argv)
                except SystemExit:
                    pass
        with contextlib.redirect_stderr(io.StringIO()):
            assert cli.main(["service", "stop", "--help"]) == 2
    finally:
        service.set_paused, service.stop, service.install, loop.run = origs
    assert ran == []


def test_a_closed_board_with_the_same_title_is_not_the_board():
    with factory_home() as h:
        w = Work(h)
        w.server.project(w.make_board())["closed"] = True
        w.make_board(("Fix", "Ready"))
        assert [(c.name, c.status) for c in loop.board(w.site, w.site.read())] == [("factory-site.ticket.1", "Ready")]


def test_a_copy_without_a_usable_sign_in_is_read_again():
    with factory_home() as h:
        w = Work(h, edited("identity: machine-user", "identity: app"))  # app without its ids
        w.make_board()
        assert quiet(loop.run, ORG, once=True, site_=w.site, found={}, ping=lambda cfg: None)[0] == 1
        w.text = TEMPLATE
        assert quiet(loop.run, ORG, once=True, site_=w.site, found={}, ping=lambda cfg: None)[0] == 0


def test_the_loop_outlives_a_lost_copy_and_stops_only_when_it_never_had_a_config():
    with factory_home() as h:
        w = Work(h)
        w.make_board()
        waits = []

        def no_gh(org):
            raise site.SiteError("offline")

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                raise KeyboardInterrupt
            w.site.copy.unlink()
            w.site.seed = no_gh

        with contextlib.suppress(KeyboardInterrupt):
            quiet(loop.run, ORG, site_=w.site, found={}, ping=lambda cfg: None, sleep=sleep)
        assert waits == [300, 300]
        assert quiet(loop.run, ORG, site_=w.site, found={}, ping=lambda cfg: None, sleep=sleep)[0] == 1 and len(waits) == 2


def test_status_without_github_still_shows_the_loop():
    with factory_home() as h:
        w = Work(h)
        w.site.last_good()
        w.server.fail_next(1, 404, message="gone")
        orig, service.launchctl = service.launchctl, lambda *a: types.SimpleNamespace(returncode=1, stdout="", stderr="")
        try:
            text = "\n".join(service.status(ORG, w.site))
        finally:
            service.launchctl = orig
        assert "cannot be read" in text and "gone" in text and "loop     not running" in text, text


def test_the_template_has_what_the_github_client_needs():
    from control import config

    cfg = config.parse(TEMPLATE)
    assert set(CFG) == set(cfg["github"]) | {"identity", "app_id", "installation_id"}


def test_a_github_failure_fails_the_tick_not_the_loop():
    with factory_home() as h:
        w = Work(h)
        w.make_board()
        w.server.fail_next(1, 404, message="gone")
        rc, out = quiet(loop.run, ORG, once=True, site_=w.site, found={}, ping=lambda cfg: None)
        assert rc == 1 and GHError.__name__ in out and "gone" in out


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
