"""Where an area's factory state lives: <area>/.factory/ (item 27a). Loaded by path; stdlib only.

An AREA is a folder of the owner's (usually a git repo). site-new makes its state folder `.factory/` inside it:
id (random) and path (the area's real path when it was made), config/ (the area's login), repo/ (the bare
trusted copy), items/, inbox/, locks/, work/, shell/ (and shell/tmp), archive/. Nothing lists areas: every
command is given an area path, or finds the area from the folder it runs in. The ONE place that says where an
area's state is (state()), how a command finds its area (split()) and why a run must refuse (refusals()).
Each refusal is one line with the exact next command.
"""

import fcntl
import os
import re
import subprocess
from pathlib import Path

STATE = ".factory"
EXCLUDE_LINE = "/.factory/"
DIRS = ("config", "inbox", "items", "locks", "work", "shell", "shell/tmp", "archive", "gh")


class NotArea(Exception):
    """The folder is not an area (no .factory/id), or no area holds the current folder."""


def state(area):
    """<area>/.factory: the folder every command's site_dir is."""
    return Path(area) / STATE


def is_area(p):
    return (state(p) / "id").is_file()


def label(area):
    """The area's name in events and messages: its folder name, made plain. Not unique and not a key: it never
    finds anything (the area's path does)."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(area).name).strip("-_")
    return (name or "area")[:63]


def find(arg=None):
    """The area (its real path) named by `arg`, else the one holding the current folder (nearest first).
    NotArea if there is none: the caller exits 2 with the site-new command."""
    if arg is not None:
        p = Path(arg).resolve()
        if not is_area(p):
            raise NotArea(f"{arg} is not an area (no {STATE}/id in it): make it one with  site-new {arg}")
        return p
    here = Path.cwd().resolve()
    for p in (here, *here.parents):  # the nearest folder with .factory or .git decides
        if os.path.lexists(state(p)):
            if is_area(p):
                return p
            raise NotArea(f"{p} has a {STATE} that is not a finished area: run  site-new {p}")
        if os.path.lexists(p / ".git"):
            raise NotArea(f"{p} is a git repo but not an area: run  site-new {p}  here, or give the area's path")
    raise NotArea(f"no area holds {here}: give the area's path, or make this folder one with  site-new .")


def split(argv, rest):
    """(area, the other arguments) for a command taking `[<area>] <rest arguments>`: the area comes first when
    every argument is given, or when the first one is a folder; else it is found from the current folder."""
    if len(argv) == max(rest) + 1 or (argv and len(argv) > min(rest) and os.path.isdir(argv[0])):
        return find(argv[0]), argv[1:]
    return find(), argv


SETUP = (
    "id",
    "path",
    "site.yaml",
    "recipe.md",
    "site-file.approved",
    "gitconfig",
    "notify.json",
    "notify.log",
    "repo",
    "plugin",
    "plugin.lock",
    "person",
    *DIRS,
)


def symlinks(area):
    """The .factory paths the factory uses that are symbolic links (.factory itself, its folders and files): a link
    would send the factory's writes, or a session's re-opened folder, somewhere else. [] = none."""
    top = state(area)
    if os.path.islink(top):
        return [STATE]
    return [f"{STATE}/{n}" for n in SETUP if os.path.islink(top / n)]


def path_problem(area):
    """Why the area's path cannot be used ('' = fine): a control character (a newline breaks every line-based
    record and command shown to a person)."""
    return f"the area's path {str(area)!r} holds a control character: rename the folder" if re.search(r"[\x00-\x1f\x7f]", str(area)) else ""


def key(area):
    """The area's random id (.factory/id): the key of anything stored outside the area (events, until 27e). The
    label is for display only. ValueError if the id is not a plain hex string."""
    text = (state(area) / "id").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9a-f]{16,64}", text):
        raise ValueError(f"{STATE}/id is not a plain id")
    return text


def recorded_path(area):
    try:
        return (state(area) / "path").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def git_dir(area):
    """The area's .git folder, None for a plain folder. ValueError if .git is a file (a worktree or submodule:
    its exclude file and objects live elsewhere)."""
    g = Path(area) / ".git"
    if g.is_file() or (os.path.lexists(g) and not g.is_dir()):
        raise ValueError(f"{area} is a git worktree or submodule (its .git is a file): use the main clone as the area")
    return g if g.is_dir() else None


def exclude_lines(area):
    """The lines of <area>/.git/info/exclude ([] if there is none). The one reader of that file."""
    try:
        return (Path(area) / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def add_exclude(area):
    """Put /.factory/ in <area>/.git/info/exclude (never .gitignore: nothing is committed). True if added."""
    if git_dir(area) is None or EXCLUDE_LINE in [x.strip() for x in exclude_lines(area)]:
        return False
    info = Path(area) / ".git" / "info"
    info.mkdir(exist_ok=True)
    old = (info / "exclude").read_text(encoding="utf-8") if (info / "exclude").exists() else ""
    with open(info / "exclude", "a", encoding="utf-8") as f:
        f.write(("\n" if old and not old.endswith("\n") else "") + EXCLUDE_LINE + "\n")
    return True


def _git(wall, area, cwd, *args):
    try:
        return subprocess.run(["git", "-C", str(cwd), *wall.GIT_SAFE, *args], check=False, capture_output=True, timeout=60,
                              env=wall.git_env(state(area)), stdin=subprocess.DEVNULL)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 127, b"", str(e).encode())


def refusals(wall, area):
    """Why a run in this area must not start (one line each, with the next command); [] = fine. Any error
    reading what is needed is a refusal (fail closed)."""
    area = Path(area)
    links = symlinks(area)
    if links:
        return [
            f"{', '.join(links)} is a symbolic link (the area's state must be real folders here): move it aside and run  site-new {area}"
        ]
    now, had = str(area.resolve()), recorded_path(area)
    if wall.uncovered(now):
        return [wall.uncovered(now)]
    if not had:
        return [f"the area's setup did not finish ({STATE}/path is missing): run  site-new {now}"]
    if had != now:
        return [
            f"the area was moved or copied ({STATE}/path says {had}, it is now at {now}): if this is the right folder, run  site-new --rebind {now}"
        ]
    out = []
    try:
        g = git_dir(area)
    except ValueError as e:
        return [str(e)]
    if g is not None:
        if EXCLUDE_LINE not in [x.strip() for x in exclude_lines(area)]:
            out.append(f"{STATE}/ is not excluded from git ({EXCLUDE_LINE} missing in .git/info/exclude): run  site-new {now}")
        elif _git(wall, area, area, "check-ignore", "-q", "--no-index", f"{STATE}/id").returncode != 0:
            out.append(
                f"git does not ignore {STATE}/ (a rule un-ignores it?): fix it, then check with  git -C {now} check-ignore -v {STATE}/id"
            )
    repo = state(area) / "repo"
    if not (repo / "HEAD").is_file():  # (else git -C would find the area's own repo above it)
        return [*out, f"the area has no trusted repo at {repo}: run  site-new {now}"]
    r = _git(wall, area, repo, f"--git-dir={repo}", "ls-tree", "-r", "--name-only", "-z", "refs/heads/main", "--", STATE)
    if r.returncode != 0:
        out.append(f"cannot read the trusted repo's main: {r.stderr.decode('utf-8', 'replace').strip()[:200]} (run  site-new {now})")
    elif r.stdout.strip(b"\0"):
        out.append(
            f"the trusted repo's main tracks {STATE}/ files (never commit the area's state): commit their removal from the area's main "
            f"(git -C {now} rm -r --cached {STATE}), then keep the old copy aside and make a new one:  "
            f"mv {repo} {state(area) / 'archive'}/repo-tracked-$(date +%s) && site-new {now}"
        )
    return out


class Busy(Exception):
    pass


def lock(area):
    """The area's setup lock (site-new): an OS lock on .factory/locks/.site-new.lock (never an item name). Keep the
    returned file open; Busy if another site-new holds it."""
    d = state(area) / "locks"
    d.mkdir(parents=True, exist_ok=True)
    fh = os.fdopen(os.open(d / ".site-new.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise Busy("another site-new is setting this area up right now; run it again when it has finished") from None
    return fh


def run_lock(area):
    """The area's queue lock (site-run --all): an OS lock on .factory/locks/.run-all.lock, taken before --all changes
    anything. Keep the returned file open; Busy if another --all is running in this area (the OS frees it on exit)."""
    d = state(area) / "locks"
    d.mkdir(parents=True, exist_ok=True)
    fh = os.fdopen(os.open(d / ".run-all.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600), "r+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise Busy(
            f"another site-run --all is running in {area} right now; wait for it to finish (it stops when the queue is empty)"
        ) from None
    return fh


def tell(notify, site_dir, item_home, item, state, reason="", file="", until=""):
    """Tell the owner through the area's own hook (lib/notify.py; .factory/notify.json, no fallback anywhere). With
    no hook set up, the alert is a line in the area's own .factory/notify.log, and notify prints the warning.
    Never fails or delays a run."""
    name = label(Path(site_dir).parent)
    notify.tell(site_dir, item_home, name, item, state, reason, file, until)
    notify.refresh_board(site_dir)
