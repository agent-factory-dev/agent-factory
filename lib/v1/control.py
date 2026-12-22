"""What `factory pause|start|status|service` do. The Discord buttons (D28) call the same functions."""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

from lib.v1 import config, loop, site
from lib.v1.gh import core

ROOT = Path(__file__).resolve().parent.parent.parent
LABEL = "com.agent-factory.loop"
TEMPLATE = ROOT / "templates" / "launchd" / f"{LABEL}.plist"
PATHS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")


def command(name, fn, args, *flags):
    """Run fn(org, options) for `factory <name> [<org>] [flags]`. An unknown flag or --help runs nothing; a problem is
    one line on stderr and exit 1, not a traceback."""
    p = argparse.ArgumentParser(prog=f"factory {name}", allow_abbrev=False)
    p.add_argument("org", nargs="?", help="the GitHub org; may be left out when this Mac knows only one")
    for f in flags:
        p.add_argument(f, action="store_true")
    options = p.parse_args(args)
    try:
        return fn(site.org_from(options.org), options)
    except (site.SiteError, config.ConfigError, core.GHError, core.ConfigError, OSError) as e:
        print(f"factory: {e}", file=sys.stderr)
        return 1


def set_paused(org, value, site_=None):
    """Pause or start the factory: a commit to the site config. Returns the line to show."""
    changed = (site_ or site.Site(org)).set_paused(value)
    word = "paused" if value else "started"
    return f"{org}: {word}; the loop obeys at its next tick" if changed else f"{org}: already {word}"


def status(org, site_=None):
    """The lines of `factory status`: the config on GitHub, the loop on this Mac, launchd, the board."""
    site_ = site_ or site.Site(org)
    note = loop.running(org)
    if note is None:
        ran = "not running on this Mac"
    else:
        ran = f"running; last tick {note['at']}: {note['did']}" if note else "running"
    paused = board = "unknown"
    try:
        cfg = config.parse(site_.fetch()[0])
        paused = f"paused: {str(cfg['paused']).lower()}, a tick every {cfg['poll_seconds']} s"
        board = loop.counts(loop.board(site_, cfg))
    except (site.SiteError, config.ConfigError, core.GHError, core.ConfigError) as e:
        if paused == "unknown":
            paused = f"cannot be read: {e}"
        else:
            board = str(e)
    return [
        f"site     {org}",
        f"config   {paused}",
        f"loop     {ran}",
        f"service  {service_state()[1]}",
        f"board    {board}",
    ]


# ---- the launchd job ----


def agents_dir():
    return Path(os.environ.get("FACTORY_LAUNCHAGENTS_DIR") or Path.home() / "Library" / "LaunchAgents")


def plist_path():
    return agents_dir() / f"{LABEL}.plist"


def log_path():
    return site.home().parent / "logs" / "loop-service.log"


def render_plist(org):
    command = [sys.executable, "-I", str(ROOT / "bin" / "factory"), "run", org]
    values = {
        "LABEL": LABEL,
        "USER_HOME": str(Path.home()),
        "HOME_DIR": str(site.home().parent),
        "PATH": os.pathsep.join(os.path.expanduser(p) for p in PATHS),
        "LOG": str(log_path()),
    }
    text = TEMPLATE.read_text(encoding="utf-8")
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", escape(v))
    return text.replace("{{ARGUMENTS}}", "\n    ".join(f"<string>{escape(x)}</string>" for x in command))


def launchctl(*args):
    return subprocess.run(["launchctl", *args], check=False, capture_output=True, text=True)


def _domain():
    return f"gui/{os.getuid()}"


def service_state():
    """(is it running, one line)."""
    r = launchctl("print", f"{_domain()}/{LABEL}")
    if r.returncode != 0:
        return False, "not loaded"
    shown = re.findall(r"^\t((?:state|pid|runs|last exit code) = .*?)\s*$", r.stdout, re.MULTILINE)
    return "state = running" in shown, "loaded: " + ", ".join(shown)


def install(org, load=True):
    site_ = site.Site(org)
    try:
        site_.fetch()  # makes the local copy when there is none
    except (core.GHError, core.ConfigError, config.ConfigError):
        site_.reseed()  # the copy's sign-in no longer works: read it again while a person's gh login is at hand
        site_.fetch()  # still broken: stop here, before a job that could never work is loaded
    agents_dir().mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    plist_path().write_text(render_plist(org), encoding="utf-8")
    print(f"wrote {plist_path()}")
    if not load:
        return 0
    launchctl("enable", f"{_domain()}/{LABEL}")  # undoes an earlier `service stop`
    _unload()
    r = launchctl("bootstrap", _domain(), str(plist_path()))
    if r.returncode != 0:
        raise site.SiteError(f"launchctl bootstrap failed: {r.stderr.strip()}")
    print(f"loaded {LABEL}")
    return 0


def _unload():
    """Unload the job and wait until it is gone (launchd answers before it has finished). False when it is still there."""
    launchctl("bootout", f"{_domain()}/{LABEL}")
    for _ in range(100):  # lint: ok 10 s, then give up
        if launchctl("print", f"{_domain()}/{LABEL}").returncode != 0:
            return True
        time.sleep(0.1)  # lint: ok
    return False


def stop():
    """Unload the job and keep it off at the next login too; `service install` turns it on again."""
    launchctl("disable", f"{_domain()}/{LABEL}")
    if not _unload():
        print(f"factory: launchd did not unload {LABEL}: {service_state()[1]}", file=sys.stderr)
        return 1
    print("stopped (it stays off until `factory service install`)")
    return 0
