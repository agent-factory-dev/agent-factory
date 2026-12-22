"""The session starter: reads the registered projects and starts one fresh Claude Code session per ready deliverable.

Code, not a Claude session. It keeps no state of its own; everything it needs is in files:
  - what is ready: `lib/projects.py` (the deliverable files; a claim is the only lock between sessions);
  - one start per deliverable at a time: an OS file lock `<home>/starter/locks/<project>-<Dnn>.lock`, inherited by the
    session it starts, so a restarted starter sees a session still running (the OS frees it when the session ends);
  - a session that ended without finishing: its item is claimed by a starter on this Mac, but that lock is free;
  - the usage limit: the newest session log in `<home>/logs/starter/`, read with lib/claude_result.py;
  - room on the Mac: the 1-minute load average against the core count, and free memory against a floor.
No count of sessions appears anywhere. Loaded by path; stdlib only. See docs/projects.md.
"""

import importlib.util
import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_FREE_MB = 2048  # free memory floor: below this no session is started
INTERVAL = 120  # seconds between passes
FETCH_TIMEOUT = 60  # seconds for the `git fetch` before a start
SETTLE = 30  # seconds after a start before the room is measured again (a new session's load shows up slowly)
LABEL = "com.agent-factory.starter"
# setting -> (the claude flag, its default); an empty value leaves the flag out. `service install` keeps these in the plist.
SESSION_SETTINGS = {
    "FACTORY_STARTER_MODEL": ("--model", "sonnet"),
    "FACTORY_STARTER_EFFORT": ("--effort", "high"),
    "FACTORY_STARTER_FALLBACK_MODEL": ("--fallback-model", "claude-sonnet-5-6"),
}
EXTRA_PATH = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "lib" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


projects = _load("projects")
claude_result = _load("claude_result")
lock = _load("lock")


def home():
    return Path(os.environ.get("AGENT_FACTORY_HOME") or Path.home() / ".agent-factory")


def site():
    """The starter's own folder (lock files only); made on first use."""
    d = home() / "starter"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log(msg):
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} starter: {msg}", flush=True)


# ---- room on the Mac --------------------------------------------------------------------------------------------


def free_mb():
    """Free memory in MB (free + inactive + speculative pages from vm_stat). FACTORY_FAKE_FREE_MB fakes it (tests)."""
    fake = os.environ.get("FACTORY_FAKE_FREE_MB")
    if fake:
        return float(fake)
    try:
        out = subprocess.run(["vm_stat"], check=False, capture_output=True, text=True, timeout=10).stdout
        size = int(re.search(r"page size of (\d+) bytes", out).group(1))
        pages = sum(
            int(m.group(1)) for k in ("Pages free", "Pages inactive", "Pages speculative") if (m := re.search(rf"{k}:\s+(\d+)", out))
        )
        return pages * size / 1048576
    except (OSError, AttributeError, ValueError, subprocess.SubprocessError):
        return None


def load1():
    """1-minute load average. FACTORY_FAKE_LOAD1 fakes it (tests)."""
    fake = os.environ.get("FACTORY_FAKE_LOAD1")
    return float(fake) if fake else os.getloadavg()[0]


def room():
    """(True, "") when there is room for one more session, else (False, why). An unreadable measure is no room."""
    cores, load, free = os.cpu_count() or 1, load1(), free_mb()
    if load > cores:
        return False, f"load average {load:.1f} is over the {cores} cores"
    if free is None or free < MIN_FREE_MB:
        return False, f"free memory {free if free is None else round(free)} MB is under the {MIN_FREE_MB} MB floor"
    return True, ""


# ---- usage limit --------------------------------------------------------------------------------------------------


def logs_dir():
    return home() / "logs" / "starter"


def usage_limit(path):
    """The parsed result of a session log that ended on a usage limit, else None."""
    try:
        res = claude_result.parse(path.read_text(errors="replace"), "", 0, now=path.stat().st_mtime)
    except OSError:
        return None
    return res if res.kind == "usage-limit" else None


def paused_until(now):
    """Epoch seconds until which nothing starts, from the newest session log (a usage limit), else None."""
    try:
        logs = sorted(logs_dir().glob("*.log"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    if not logs:
        return None
    newest = logs[-1]
    res = usage_limit(newest)
    if res is None:
        return None
    until = res.reset or newest.stat().st_mtime + claude_result.BACKOFF_MINUTES * 60
    return until if until > now else None


# ---- sessions that ended without finishing ---------------------------------------------------------------------------


def host():
    return socket.gethostname().split(".")[0]


def starter_claim(meta, did):
    """The starter pid in a claim made by a starter on this Mac for this deliverable, else None."""
    m = re.fullmatch(rf"starter:{re.escape(host())}-(\d+)-{did}", meta.get("claimed-by", ""))
    return m.group(1) if m and meta.get("status") == "claimed" else None


def free_dead(folder):
    """Release each item claimed by a starter's session on this Mac that has ended (its item lock is free)."""
    name = projects.project_name(folder)[0]
    for did, (path, meta) in projects.all_items(folder).items():
        if not starter_claim(meta, did):
            continue
        item = f"{name}-{did}"
        try:
            held = lock.acquire(site(), item)
        except lock.Locked:
            continue  # the session is alive
        try:
            meta = projects.read(path)[0]  # again, under the lock: the session may have finished just before it ended
            pid = starter_claim(meta, did)
            if pid:
                logs = sorted(logs_dir().glob(f"{item}-[0-9]*-{pid}.log"))  # the name holds the start time
                limited = bool(logs) and usage_limit(logs[-1]) is not None
                projects.release_dead(folder, did, meta["claimed-by"], limited)
                log(f"released {item}: its session ended " + ("on a usage limit" if limited else "without finishing"))
        except (projects.Fail, OSError) as e:
            log(f"could not release {item}: {str(e)[:300]}")
        finally:
            held.close()


# ---- starting a session ---------------------------------------------------------------------------------------------


def claude_binary():
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([*(os.path.expanduser(p) for p in EXTRA_PATH), env.get("PATH", "")])
    return os.environ.get("FACTORY_CLAUDE") or shutil.which("claude", path=env["PATH"]) or "claude", env


KEYCHAIN_ITEM = "agent-factory-claude-token"


def keychain_token():
    """The long-lived token made by `claude setup-token`, read from the keychain now; "" when there is none."""
    try:
        r = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_ITEM, "-w"], check=False, capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError) as e:
        log(f"could not read the keychain item {KEYCHAIN_ITEM}: {type(e).__name__}")
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def main_checkout(folder):
    """The main checkout of the repository the project folder is in (the parent of the shared .git directory)."""
    common = projects.git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return Path(common).parent


def max_releases():
    try:
        return max(1, int(os.environ.get("FACTORY_STARTER_MAX_RELEASES", "3")))
    except ValueError:
        return 3


def brief(folder, did, who, work):
    return (
        f"You are a fresh, disposable session with one job: deliverable {did} of the project in {folder}. "
        f"Read {folder}/HOW-TO-PICK-UP.md, then that folder's {did}-*.md file, and follow them exactly. "
        f"Your worktree is {work}, already made for you: create your branch there (`git switch -c <branch from the file>`) "
        f"and make no second worktree. Write Log lines, ticks and Proof with `factory-project log|tick|proof`, never by hand. "
        f"Your name is {who}: claim with `take {did} {who}`; if the take is refused, stop at once."
    )


def fetch(repo):
    """Update origin/main; a failure is logged and the last fetched origin/main is used."""
    try:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        cmd = ["git", "-C", str(repo), "fetch", "-q", "origin", "main"]
        r = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=FETCH_TIMEOUT, env=env)
        why = (r.stderr.strip() or f"exit {r.returncode}") if r.returncode else ""
    except subprocess.TimeoutExpired:
        why = f"no answer in {FETCH_TIMEOUT} s"
    if why:
        log(f"git fetch failed in {repo}, using the last fetched origin/main: {why[:300]}")


def start_session(folder, name, did, held_lock, children):
    """Make the worktree, start `claude -p` in it (the lock file is inherited), return the Popen."""
    repo = main_checkout(folder)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1000000:06d}"
    work = repo / ".claude" / "worktrees" / f"start-{did}-{stamp}-{os.getpid()}"
    fetch(repo)
    projects.git(repo, "worktree", "add", "--detach", str(work), "origin/main")
    who = f"starter:{host()}-{os.getpid()}-{did}"
    binary, env = claude_binary()
    token = keychain_token()
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token  # never logged, never written to a file
    log(
        f"{who}: " + ("long-lived Claude token from the keychain" if token else "no long-lived Claude token; the interactive login is used")
    )
    mode = os.environ.get("FACTORY_STARTER_PERMISSION_MODE", "auto")
    cmd = [
        binary,
        "-p",
        brief(folder, did, who, work),
        "--output-format",
        "json",
    ]
    for key, (flag, default) in SESSION_SETTINGS.items():
        if value := os.environ.get(key, default):
            cmd += [flag, value]
    if mode:
        cmd += ["--permission-mode", mode]
    logs_dir().mkdir(parents=True, exist_ok=True)
    base = logs_dir() / f"{name}-{stamp}-{os.getpid()}"
    out, err = open(f"{base}.log", "w"), open(f"{base}.err", "w")  # noqa: SIM115 (the child owns them)
    os.set_inheritable(held_lock.fileno(), True)
    proc = subprocess.Popen(
        cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, pass_fds=(held_lock.fileno(),), start_new_session=True
    )
    out.close()
    err.close()
    children.append(proc)
    log(f"started {who} (pid {proc.pid}) in {work}; log {base}.log")
    return proc


def ready_ids(folder):
    items, t = projects.all_items(folder), projects.now()
    return [did for did in items if projects.why_not(did, items, t) is None]


def one_pass(children, now=None, settle=None):
    """One pass over every registered project. Returns the number of sessions started (for the log and tests)."""
    now = time.time() if now is None else now
    settle = SETTLE if settle is None else settle
    children[:] = [c for c in children if c.poll() is None]  # reap the ones that ended
    for folder in projects.registered():
        try:
            free_dead(folder)
        except (projects.Fail, OSError) as e:  # an unreadable project must not stop the others
            log(f"could not look for ended sessions in {folder}: {str(e)[:300]}")
    until = paused_until(now)
    if until:
        log(f"usage limit: nothing starts until {claude_result.stamp(until)}")
        return 0
    started = 0
    for folder in projects.registered():
        if not (Path(folder) / "project.md").is_file():
            log(f"skip {folder}: no project.md")
            continue
        name = projects.project_name(folder)[0]
        for did in ready_ids(folder):
            try:
                if projects.hold_if_stalled(folder, did, max_releases()):
                    log(f"held {name}-{did}: no progress after {max_releases()} releases")
                    continue
            except (projects.Fail, OSError) as e:
                log(f"could not check {name}-{did} for progress: {str(e)[:300]}")
                continue
            ok, why = room()
            if not ok:
                log(f"no room ({why}): waiting")
                return started
            item = f"{name}-{did}"
            try:
                held = lock.acquire(site(), item)
            except lock.Locked:
                continue  # a session of an earlier pass (or starter) is still running it
            try:
                start_session(folder, item, did, held, children)
                started += 1
            except (projects.Fail, OSError) as e:
                log(f"could not start {item}: {str(e)[:300]}")
            finally:
                held.close()  # the session holds its own copy of the lock
            if settle:
                time.sleep(settle)
    return started


def start(argv):
    once = "--once" in argv
    interval = float(os.environ.get("FACTORY_STARTER_INTERVAL") or INTERVAL)
    settle = float(os.environ["FACTORY_STARTER_SETTLE"]) if os.environ.get("FACTORY_STARTER_SETTLE") else SETTLE
    try:
        me = lock.acquire(site(), "starter")
    except lock.Locked:
        log("another starter is running")
        return 1
    children = []
    while True:
        try:
            one_pass(children, settle=settle)
        except Exception as e:  # noqa: BLE001 (a bad pass must not end the service)
            log(f"pass failed: {type(e).__name__}: {str(e)[:300]}")
        if once:
            break
        time.sleep(interval)
    me.close()
    return 0


# ---- launchd service ----------------------------------------------------------------------------------------------


def agents_dir():
    return Path(os.environ.get("FACTORY_LAUNCHAGENTS_DIR") or Path.home() / "Library" / "LaunchAgents")


def plist_path():
    return agents_dir() / f"{LABEL}.plist"


def xml_text(s):
    return s.replace("&", "&amp;").replace("<", "&lt;")


def kept_settings():
    """The session settings for the plist: from the environment, else from the plist already there, else left out."""
    old = plistlib.loads(plist_path().read_bytes()).get("EnvironmentVariables", {}) if plist_path().is_file() else {}
    now = {**old, **os.environ}
    return {k: now[k] for k in SESSION_SETTINGS if k in now}


def render_plist():
    text = (ROOT / "templates" / "launchd" / "starter.plist").read_text()
    path = os.pathsep.join(os.path.expanduser(p) for p in EXTRA_PATH)
    values = {
        "LABEL": LABEL,
        "ARGUMENTS": [sys.executable, "-I", str(ROOT / "bin" / "factory-project"), "start"],
        "HOME_DIR": str(home()),
        "USER_HOME": str(Path.home()),
        "PATH": path,
        "LOG": str(logs_dir().parent / "starter-service.log"),
    }
    values = {k: [v] if isinstance(v, str) else v for k, v in values.items()}
    for k, items in values.items():
        xml = "\n    ".join(f"<string>{xml_text(x)}</string>" for x in items)
        text = text.replace("{{" + k + "}}", xml if k == "ARGUMENTS" else xml[len("<string>") : -len("</string>")])
    kept = [f"\n    <key>{k}</key><string>{xml_text(v)}</string>" for k, v in kept_settings().items()]
    return text.replace("{{SETTINGS}}", "".join(kept))


def launchctl(*args):
    return subprocess.run(["launchctl", *args], check=False, capture_output=True, text=True)


def service(argv):
    sub = argv[0] if argv else ""
    target = f"gui/{os.getuid()}/{LABEL}"
    if sub == "install":
        agents_dir().mkdir(parents=True, exist_ok=True)
        logs_dir().parent.mkdir(parents=True, exist_ok=True)
        plist_path().write_text(render_plist())
        print(f"wrote {plist_path()}")
        if "--no-load" in argv:
            return 0
        launchctl("bootout", target)
        r = launchctl("bootstrap", f"gui/{os.getuid()}", str(plist_path()))
        if r.returncode != 0:
            raise projects.Fail(f"launchctl bootstrap failed: {r.stderr.strip()}")
        print(f"loaded {LABEL}")
        return 0
    if sub == "status":
        print(f"plist: {plist_path()} ({'present' if plist_path().is_file() else 'missing'})")
        r = launchctl("print", target)
        if r.returncode != 0:
            print("launchd: not loaded")
            return 1
        shown = [x.strip() for x in r.stdout.splitlines() if re.match(r"\s*(state|pid|last exit code|runs) =", x)]
        print("launchd: loaded\n  " + "\n  ".join(shown))
        return 0 if any(x.startswith("state = running") for x in shown) else 1
    if sub == "stop":
        r = launchctl("bootout", target)
        print("stopped (the plist stays; `service install` loads it again)" if r.returncode == 0 else "not loaded")
        return 0
    raise projects.Fail("usage: factory-project service install [--no-load] | status | stop")
