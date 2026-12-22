#!/usr/bin/env python3
"""D08: the session starter against temp git repos with a stand-in `claude`. No Claude, no network, no launchd."""

import contextlib
import importlib.util
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = str(ROOT / "bin" / "factory-project")
STUB = str(ROOT / "tests" / "stub_starter_claude.py")
failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        failures.append(name)


tmp = Path(tempfile.mkdtemp(prefix="factory-test-"))
home = tmp / "home"
home.mkdir()
(tmp / "gitconfig").write_text("[user]\n\tname = t\n\temail = t@example.invalid\n")
os.environ.update(
    AGENT_FACTORY_HOME=str(home),
    GIT_CONFIG_GLOBAL=str(tmp / "gitconfig"),
    GIT_CONFIG_SYSTEM="/dev/null",
    FACTORY_CLAUDE=STUB,
    FACTORY_FAKE_LOAD1="0.1",
    FACTORY_FAKE_FREE_MB="16000",
    FACTORY_STARTER_SETTLE="0",
)
os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)  # the "no token" case must start from a clean env
SETTINGS = ("FACTORY_STARTER_MODEL", "FACTORY_STARTER_EFFORT", "FACTORY_STARTER_FALLBACK_MODEL")
for key in SETTINGS:  # a session the real starter started inherits them
    os.environ.pop(key, None)
spec = importlib.util.spec_from_file_location("starter", ROOT / "lib" / "starter.py")
starter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(starter)
ENV = dict(os.environ)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def deliverable(did, needs="[]", touches="[x]", status="open", claimed_by="none", expires="none"):
    return (
        f"---\nid: {did}\ntitle: {did} thing\nstatus: {status}\nclaimed-by: {claimed_by}\nclaimed-at: none\nexpires: {expires}\n"
        f"held-reason: none\nneeds: {needs}\ntouches: {touches}\nbranch: b\n---\n\n# {did}\n\n## Done when\n- [ ] a box\n\n## Proof\n\n## Log\n"
    )


counter = [0]


def project(files):
    """A fresh repo with one project folder, registered as the only project; the stub's run list is emptied."""
    counter[0] += 1
    repo = tmp / f"r{counter[0]}"
    folder = repo / "proj"
    folder.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (folder / "project.md").write_text(f"---\nproject: demo{counter[0]}\n---\n# demo\n")
    for name, text in files.items():
        (folder / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "remote", "add", "origin", str(repo))  # its own origin: a fetch makes origin/main the same as main
    (home / "projects.json").write_text(json.dumps({"projects": [str(folder)]}))
    (home / "stub-runs.txt").write_text("")
    shutil.rmtree(home / "logs", ignore_errors=True)
    return repo, folder


def runs(want=0):
    """The stub's run lines; waits up to 10 s for `want` of them (a started session takes a moment to write its line)."""
    for _ in range(50):
        if len((home / "stub-runs.txt").read_text().splitlines()) >= want:
            break
        time.sleep(0.2)
    return [x.split() for x in (home / "stub-runs.txt").read_text().splitlines()]


def mode(m):
    (home / "stub-mode").write_text(m)
    (home / "release").unlink(missing_ok=True)


def wait(children):
    for c in children:
        c.wait(timeout=60)


def meta(folder, did):
    return projects.read(next(Path(folder).glob(f"{did}-*.md")))[0]


def set_expires(repo, folder, did, value):
    p = next(Path(folder).glob(f"{did}-*.md"))
    p.write_text("\n".join(f"expires: {value}" if x.startswith("expires:") else x for x in p.read_text().split("\n")))
    git(repo, "commit", "-q", "-am", "set expires")


def claimed(repo, *files):
    """Wait (up to 10 s) until each file's claim is committed."""
    for _ in range(50):
        if all("status: claimed" in git(repo, "show", f"HEAD:proj/{f}") for f in files):
            return
        time.sleep(0.2)


def ended(item):
    """Wait (up to 10 s) until no session holds the item's lock."""
    for _ in range(50):
        try:
            starter.lock.acquire(home / "starter", item).close()
            return
        except starter.lock.Locked:
            time.sleep(0.2)


def logged(fn):
    """(what fn returned, what the starter printed meanwhile)"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = fn()
    return got, buf.getvalue()


def pass_(now=None):
    children = []
    n = starter.one_pass(children, now=now, settle=0)
    wait(children)
    return n


projects = starter.projects
try:
    # 1. two ready, no overlap -> two sessions in one pass, each claimed by starter:...
    mode("busy")
    repo, folder = project({"D01-a.md": deliverable("D01", touches="[lib/a]"), "D02-b.md": deliverable("D02", touches="[lib/b]")})
    children = []
    n = starter.one_pass(children, settle=0)
    claimed(repo, "D01-a.md", "D02-b.md")
    check("two ready deliverables with no overlap start two sessions in one pass", n == 2 and len(runs(2)) == 2, f"{n} {runs()}")
    check(
        "each session claimed its deliverable as starter:...",
        all(meta(folder, d).get("claimed-by", "").startswith("starter:") for d in ("D01", "D02")),
    )
    check("each session ran in its own worktree", len({r[3] for r in runs()}) == 2 and all("/start-D0" in r[3] for r in runs()))
    check("a live claim starts none", pass_() == 0 and len(runs()) == 2)
    (home / "release").write_text("x")
    wait(children)

    # 2. needs not done, held, live claim: none
    repo, folder = project(
        {"D01-a.md": deliverable("D01", status="open", touches="[a]"), "D02-b.md": deliverable("D02", needs="[D01]", touches="[b]")}
    )
    mode("hang")  # D01 starts and waits before its take; D02 waits on it
    children = []
    n = starter.one_pass(children, settle=0)
    check(
        "a deliverable whose needs: is not done starts none (only D01 started)", n == 1 and [r[0] for r in runs(1)] == ["D01"], str(runs())
    )
    (home / "release").write_text("x")
    wait(children)
    repo, folder = project({"D01-a.md": deliverable("D01", status="held")})
    mode("take")
    check("a held deliverable starts none", pass_() == 0 and runs() == [])
    far = (datetime.now(UTC) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%MZ")
    repo, folder = project({"D01-a.md": deliverable("D01", status="claimed", claimed_by="someone", expires=far)})
    check("a live claim (someone else's) starts none", pass_() == 0 and runs() == [])

    # 3. lapsed claim starts one
    repo, folder = project({"D01-a.md": deliverable("D01", status="claimed", claimed_by="old", expires="2020-01-01T00:00Z")})
    check("a lapsed claim starts one", pass_() == 1 and len(runs()) == 1 and meta(folder, "D01")["claimed-by"].startswith("starter:"))

    # 4. exits without done: the next pass releases it, with a Log line, and it is ready again
    repo, folder = project({"D01-a.md": deliverable("D01")})
    pass_()
    check("(dead) the ended session left its claim, not lapsed", projects.why_not("D01", projects.all_items(folder), projects.now()))
    who = meta(folder, "D01")["claimed-by"]
    starter.free_dead(folder)
    log_text = projects.meta_log(next(folder.glob("D01-*.md")))
    check("(dead) the release is in the Log", f"{who}: release: session ended without finishing" in log_text, log_text)
    check(
        "(dead) the item is open and ready again",
        meta(folder, "D01")["status"] == "open" and starter.ready_ids(folder) == ["D01"],
        str(meta(folder, "D01")),
    )
    pass_()
    check("(dead) one pass releases the next dead session's item and starts a new one", pass_() == 1 and len(runs(3)) == 3, str(runs()))

    # 5. usage limit: nothing until the reset time
    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("limit")
    check("(limit) first pass starts the session", pass_() == 1)
    until = starter.paused_until(time.time())
    check(
        "the log's usage limit gives a reset time about 2 hours ahead", until is not None and 6000 < until - time.time() < 7300, str(until)
    )
    check("a usage limit starts nothing before the reset", pass_() == 0 and len(runs()) == 1)
    mode("take")
    check("it starts again after the reset time", pass_(now=until + 60) == 1 and len(runs()) == 2)

    # 6. done end to end
    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("done")
    pass_()
    m = meta(folder, "D01")
    check(
        "a session that runs done leaves status: done under a starter: name",
        m["status"] == "done" and m["claimed-by"].startswith("starter:"),
        str(m),
    )
    check("a done deliverable is never started again", pass_() == 0 and len(runs()) == 1)

    # 7. kill the starter mid-pass: no deliverable gets two sessions
    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("hang")
    env = dict(ENV, FACTORY_STARTER_INTERVAL="1")
    p1 = subprocess.Popen([sys.executable, "-I", BIN, "start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if runs():
            break
        time.sleep(0.2)
    p1.kill()
    p1.wait()
    check("the starter started one session before it was killed", len(runs(1)) == 1, str(runs()))
    r = subprocess.run([sys.executable, "-I", BIN, "start", "--once"], check=False, env=env, capture_output=True, text=True, timeout=60)
    time.sleep(1)
    check(
        "a restarted starter starts no second session for the same deliverable", r.returncode == 0 and len(runs()) == 1, r.stdout + r.stderr
    )
    (home / "release").write_text("x")
    for _ in range(100):
        if meta(folder, "D01").get("claimed-by", "").startswith("starter:"):
            break
        time.sleep(0.2)
    check("the one session claimed it", meta(folder, "D01").get("claimed-by", "").startswith("starter:"))
    ended(f"demo{counter[0]}-D01")

    # 7b. a session outlives its starter: a new starter leaves its claim alone while it runs, then releases it
    def once():
        return subprocess.run(
            [sys.executable, "-I", BIN, "start", "--once"], check=False, env=ENV, capture_output=True, text=True, timeout=60
        )

    repo, folder = project({"D01-a.md": deliverable("D01")})
    item = f"demo{counter[0]}-D01"
    mode("busy")
    once()  # this starter is gone when it returns; its session runs on
    claimed(repo, "D01-a.md")
    first = meta(folder, "D01")
    r = once()
    check("(dead) a live session of an earlier starter keeps its claim", meta(folder, "D01") == first and len(runs()) == 1, r.stdout)
    set_expires(repo, folder, "D01", "2020-01-01T00:00Z")
    r = once()
    m = meta(folder, "D01")
    check(
        "(dead) even with a lapsed lease a live session is not released",
        m["claimed-by"] == first["claimed-by"] and m["status"] == "claimed" and len(runs()) == 1,
        r.stdout,
    )
    (home / "release").write_text("x")
    ended(item)
    mode("take")
    r = once()
    check(
        "(dead) once it has ended, a later starter releases it and starts another", len(runs(2)) == 2 and "released" in r.stdout, r.stdout
    )
    ended(item)

    # 7c. claims not made by a starter on this Mac stay
    h = starter.host()
    others = ("someone", "claude-D01-k7", f"starter:other-{h}-1-D01", f"starter:{h}-2-1-D01", f"starter:{h}-1-D02", f"starter:{h}-D01")
    for by in others:
        repo, folder = project({"D01-a.md": deliverable("D01", status="claimed", claimed_by=by, expires=far)})
        before = git(repo, "rev-parse", "HEAD")
        check(
            f"(dead) a claim by {by.replace(h, '<host>')} is not touched",
            pass_() == 0 and meta(folder, "D01")["claimed-by"] == by and git(repo, "rev-parse", "HEAD") == before,
        )

    # 7d. the claim is read again under the item lock, which is held through the release
    mine = f"starter:{h}-1-D01"
    repo, folder = project({"D01-a.md": deliverable("D01", status="claimed", claimed_by=mine, expires=far)})
    real_acquire, real_release = starter.lock.acquire, projects.release_dead

    def finished_first(d, i):
        p = folder / "D01-a.md"
        p.write_text(p.read_text().replace("status: claimed", "status: done"))
        return real_acquire(d, i)

    starter.lock.acquire = finished_first
    _, out = logged(lambda: starter.free_dead(folder))
    starter.lock.acquire = real_acquire
    check(
        "(dead) a session that finished just before the lock was taken: seen under the lock, no release tried",
        meta(folder, "D01")["status"] == "done" and out == "",
        out,
    )
    repo, folder = project({"D01-a.md": deliverable("D01", status="claimed", claimed_by=mine, expires=far)})
    item, lock_held = f"demo{counter[0]}-D01", []

    def watched(*a):
        real_release(*a)
        try:
            real_acquire(home / "starter", item).close()
            lock_held.append(False)
        except starter.lock.Locked:
            lock_held.append(True)

    projects.release_dead = watched
    starter.free_dead(folder)
    projects.release_dead = real_release
    check("(dead) the item lock is held through the release", lock_held == [True] and meta(folder, "D01")["status"] == "open")

    bad = tmp / "bad"
    bad.mkdir()
    (bad / "project.md").write_text("---\nproject: bad\n---\n")
    (bad / "D01-x.md").write_text("no front matter\n")
    repo, folder = project({"D01-a.md": deliverable("D01")})
    (home / "projects.json").write_text(json.dumps({"projects": [str(folder), str(bad)]}))
    mode("take")
    children = []
    try:
        starter.one_pass(children, settle=0)
    except projects.Fail:
        pass  # the unreadable project still ends the pass at its own turn; the service logs it
    wait(children)
    check("(dead) a project with an unreadable file does not stop the one before it", len(runs(1)) == 1)

    # 7e. such releases count toward the no-progress limit; one on a usage limit does not, and is freed during the pause
    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("take")
    got = [pass_() for _ in range(5)]
    m = meta(folder, "D01")
    check(
        "(dead) an item whose sessions keep dying is held after 3",
        got == [1, 1, 1, 0, 0] and m["status"] == "held" and m["held-reason"] == "no progress after 3 releases",
        f"{got} {m}",
    )
    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("takelimit")
    pass_()
    check("(dead) the limited session left a claim", meta(folder, "D01")["status"] == "claimed")
    n, out = logged(pass_)
    p = folder / "D01-a.md"
    check(
        "(dead) a usage limit: released in the pass that starts nothing, not counted",
        n == 0
        and "usage limit: nothing starts" in out
        and meta(folder, "D01")["status"] == "open"
        and projects.releases_without_progress(p) == 0,
        out,
    )
    check("(dead) its Log line says why", "release: session ended on a usage limit" in projects.meta_log(p))

    # 7f. the worktree comes from a fresh origin/main; a failed fetch is logged and the last fetched one is used
    mode("take")
    repo, folder = project({"D01-a.md": deliverable("D01")})
    origin = tmp / "origin.git"
    git(tmp, "clone", "-q", "--bare", str(repo), str(origin))
    git(repo, "remote", "set-url", "origin", str(origin))
    git(tmp, "clone", "-q", str(origin), str(tmp / "other"))
    git(tmp / "other", "commit", "-q", "--allow-empty", "-m", "newer")
    git(tmp / "other", "push", "-q", "origin", "main")
    newer = git(tmp / "other", "rev-parse", "HEAD")
    pass_()
    check(
        "(fetch) the worktree is at the newest origin/main, not the stale local main",
        git(runs(1)[0][3], "rev-parse", "HEAD") == newer != git(repo, "rev-parse", "main"),
    )
    git(repo, "remote", "set-url", "origin", str(tmp / "gone.git"))
    n, out = logged(pass_)
    check(
        "(fetch) a failed fetch is logged and the last fetched origin/main is used",
        n == 1 and "git fetch failed" in out and git(runs(2)[1][3], "rev-parse", "HEAD") == newer,
        out,
    )

    # 8. room: load and memory
    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("take")
    os.environ["FACTORY_FAKE_LOAD1"] = "999"
    check("load average over the core count starts nothing", pass_() == 0 and runs() == [])
    os.environ["FACTORY_FAKE_LOAD1"] = "0.1"
    os.environ["FACTORY_FAKE_FREE_MB"] = "100"
    check("free memory under the floor starts nothing", pass_() == 0 and runs() == [])
    os.environ["FACTORY_FAKE_FREE_MB"] = "16000"
    check("with room it starts", pass_() == 1)
    src = (ROOT / "lib" / "starter.py").read_text().lower()
    check(
        "no count of sessions in the code", not any(w in src for w in ("max_sessions", "max_parallel", "max_concurrent", "limit_sessions"))
    )

    # 9. a second starter is refused
    held = starter.lock.acquire(home / "starter", "starter")
    r = subprocess.run([sys.executable, "-I", BIN, "start", "--once"], check=False, env=ENV, capture_output=True, text=True, timeout=60)
    check("a second starter exits at once", r.returncode == 1 and "another starter" in r.stdout, r.stdout + r.stderr)
    held.close()

    # 10. the launchd job's plist
    agents = tmp / "agents"
    r = subprocess.run(
        [sys.executable, "-I", BIN, "service", "install", "--no-load"],
        check=False,
        env=dict(ENV, FACTORY_LAUNCHAGENTS_DIR=str(agents)),
        capture_output=True,
        text=True,
    )
    pl = (
        plistlib.loads((agents / "com.agent-factory.starter.plist").read_bytes())
        if (agents / "com.agent-factory.starter.plist").exists()
        else {}
    )
    check(
        "service install writes a plist that runs start at load and restarts it",
        r.returncode == 0
        and pl.get("RunAtLoad") is True
        and pl.get("KeepAlive") is True
        and pl.get("ProgramArguments", [None])[-1] == "start"
        and "-I" in pl["ProgramArguments"]
        and pl["ProgramArguments"][-2].endswith("bin/factory-project"),
        r.stderr + str(pl),
    )

    check("service install leaves unset settings out of the plist", pl and not set(SETTINGS) & set(pl["EnvironmentVariables"]), str(pl))
    given = dict(zip(SETTINGS, ("claude-opus-5-6", "a<b&c", ""), strict=True))
    subprocess.run(
        [sys.executable, "-I", BIN, "service", "install", "--no-load"],
        check=True,
        env=dict(ENV, FACTORY_LAUNCHAGENTS_DIR=str(agents), **given),
        capture_output=True,
    )
    pl = plistlib.loads((agents / "com.agent-factory.starter.plist").read_bytes())
    check(
        "service install writes the model, effort and fallback settings into the plist",
        {k: pl["EnvironmentVariables"].get(k) for k in SETTINGS} == given,
        str(pl),
    )
    subprocess.run(
        [sys.executable, "-I", BIN, "service", "install", "--no-load"],
        check=True,
        env=dict(ENV, FACTORY_LAUNCHAGENTS_DIR=str(agents), FACTORY_STARTER_EFFORT="max"),
        capture_output=True,
    )
    pl = plistlib.loads((agents / "com.agent-factory.starter.plist").read_bytes())
    check(
        "a reinstall changes the setting that is set and keeps the others",
        {k: pl["EnvironmentVariables"].get(k) for k in SETTINGS} == {**given, "FACTORY_STARTER_EFFORT": "max"},
        str(pl),
    )

    # 11. release limit: 3 releases with no tick/proof -> held, nothing started
    def fp(*a):
        return subprocess.run([sys.executable, "-I", BIN, *a], check=True, env=ENV, capture_output=True, text=True)

    repo, folder = project({"D01-a.md": deliverable("D01")})
    mode("take")
    for _ in range(3):
        fp("take", str(folder), "D01", "w")
        fp("release", str(folder), "D01", "w")
    check("(limit) 3 releases with no progress: the pass starts nothing", pass_() == 0 and runs() == [])
    m = meta(folder, "D01")
    check(
        "(limit) the deliverable is held: no progress after 3 releases",
        m["status"] == "held" and m["held-reason"] == "no progress after 3 releases",
        str(m),
    )
    repo, folder = project({"D01-a.md": deliverable("D01")})
    for i in range(3):
        fp("take", str(folder), "D01", "w")
        if i == 1:
            fp("tick", str(folder), "D01", "w", "1")
        fp("release", str(folder), "D01", "w")
    check("(limit) a tick between releases resets the count: it starts", pass_() == 1 and len(runs()) == 1)
    os.environ["FACTORY_STARTER_MAX_RELEASES"] = "1"
    repo, folder = project({"D01-a.md": deliverable("D01")})
    fp("take", str(folder), "D01", "w")
    fp("release", str(folder), "D01", "w")
    check("(limit) FACTORY_STARTER_MAX_RELEASES=1 holds after one release", pass_() == 0 and meta(folder, "D01")["status"] == "held")
    del os.environ["FACTORY_STARTER_MAX_RELEASES"]

    repo, folder = project({"D01-a.md": deliverable("D01")})
    for _ in range(3):
        fp("take", str(folder), "D01", "w")
        fp("release", str(folder), "D01", "w")
    p = next(Path(folder).glob("D01-*.md"))
    check("(limit) stalled: held", pass_() == 0 and meta(folder, "D01")["status"] == "held")
    p.write_text(p.read_text().rstrip("\n") + "\n- 2026-12-21T10:00Z owner: go ahead\n")
    git(repo, "commit", "-q", "-am", "owner answer")
    check("(limit) an owner: line starts the count again", projects.releases_without_progress(p) == 0)
    fp("take", str(folder), "D01", "w")
    fp("release", str(folder), "D01", "w")
    fp("take", str(folder), "D01", "w")
    fp("proof", str(folder), "D01", "w", "x")
    check("(limit) a proof line resets the count", projects.releases_without_progress(p) == 0)

    # 12. the brief names the worktree and the branch command
    b = starter.brief("/p/folder", "D04", "starter:h-1-D04", "/r/.claude/worktrees/start-D04-x")
    check(
        "the brief names the worktree path and says to create the branch there",
        "/r/.claude/worktrees/start-D04-x" in b and "git switch -c" in b and "no second worktree" in b,
        b,
    )
    # 13. the long-lived Claude token: passed to the session when the keychain has one, never logged
    FAKE_VALUE = "not-a-real-value-7f3a9c"
    env_file = home / "stub-env.txt"
    real_reader = starter.keychain_token
    mode("take")
    for label, reader, want in (("with a keychain token", lambda: FAKE_VALUE, "True"), ("without one", lambda: "", "False")):
        starter.keychain_token = reader
        env_file.unlink(missing_ok=True)
        repo, folder = project({"D01-a.md": deliverable("D01")})
        pass_()
        runs(1)
        got = env_file.read_text().split() if env_file.exists() else []
        check(f"(token) {label}: session env has CLAUDE_CODE_OAUTH_TOKEN = {want}", got == ["D01", f"token-set={want}"], got)
    starter.keychain_token = lambda: FAKE_VALUE
    repo, folder = project({"D01-a.md": deliverable("D01")})
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pass_()
    runs(1)
    leaks = [str(f) for f in (home / "logs").rglob("*") if f.is_file() and FAKE_VALUE in f.read_text()]
    check("(token) the starter's log and the session's logs never contain the token", FAKE_VALUE not in buf.getvalue() and not leaks, leaks)
    check("(token) the starter's log says a token was used", "long-lived Claude token from the keychain" in buf.getvalue(), buf.getvalue())
    starter.keychain_token = real_reader
    old_run = starter.subprocess.run
    starter.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("security"))
    check("(token) a missing `security` command gives no token", starter.keychain_token() == "")
    starter.subprocess.run = old_run

    # 14. model, effort and fallback model on the session's command line
    def session_flags(**settings):
        project({"D01-a.md": deliverable("D01")})
        mode("take")
        (home / "stub-args.txt").unlink(missing_ok=True)
        os.environ.update(settings)
        pass_()
        for key in settings:
            del os.environ[key]
        args = json.loads((home / "stub-args.txt").read_text())
        return {f: args[args.index(f) + 1] for f in ("--model", "--effort", "--fallback-model") if f in args}

    got = session_flags()
    check(
        "(settings) defaults: effort high, fallback claude-sonnet-5-6",
        got == {"--model": "sonnet", "--effort": "high", "--fallback-model": "claude-sonnet-5-6"},
        str(got),
    )
    got = session_flags(**dict(zip(SETTINGS, ("m1", "max", "m2"), strict=True)))
    check("(settings) set values are passed through", got == {"--model": "m1", "--effort": "max", "--fallback-model": "m2"}, str(got))
    got = session_flags(**dict.fromkeys(SETTINGS, ""))
    check("(settings) an empty value leaves the flag out", got == {}, str(got))
finally:
    for _ in range(3):
        (home / "release").write_text("x")
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} failure(s)")
sys.exit(1 if failures else 0)
