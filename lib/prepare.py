"""The prepare step (decision 2026-12-18-prepare-step, amended 2026-12-19): the site file's `prepare:` command (a frozen
lock-file install, `uv sync --frozen`), run by site-run OUTSIDE the wall for each fresh item clone of the trusted main, so
the repo's checks work inside the wall, which has no network. Standard library only.
Version 1 (delivery/session.py) calls install() and passes the command itself; step(), keeps_step() and what is said here of
site-run, items and the site file are the prototype's, in archive/.

Guard rails (install()'s are tested in tests/test_lib_prepare.sh and tests/test_lib_prepare_uv.sh):
- Only on a fresh clone of the trusted main: site-run calls step() right after `git clone -b main`, before the item's
  commits are fetched or checked out and before any session starts. step() checks that the clone's HEAD is on the trusted
  main, that the clone holds nothing but what git put there (no `.venv` either), and that work/ holds nothing but item
  clones. A resume makes a new clone, so it runs on that.
- The argv comes only from the approved, hash-pinned site file (lib/recipe.py prepare_argv: `uv sync` with --frozen or
  --locked and a fixed set of flags); `--no-install-workspace` is always added. The uv binary is the first `uv` on the
  factory's own PATH (trusted like PATH and FACTORY_CLAUDE); nothing comes from the item, the clone or the session.
- Third-party packages: wheels only (UV_NO_BUILD=1; `uv sync ... --no-install-workspace`). A dependency that has only
  an sdist (or is a local source tree that is not a workspace member) fails: the item is held stuck with the log.
- The repo's own packages (decision amended 2026-12-19, option C): every package uv.lock installs editable is then
  built (build_own) by its own PEP 660 hook, run with the venv's python in the work clone, NO network and no build
  isolation, so the backend is the one in the venv, installed from uv.lock with its sha256 checked; uv then installs
  the wheels. Each member's build-system.requires must be in uv.lock from an index with a hash for every file, else the
  step refuses (stuck). That step reads only the system, python3, uv, the clone and the venv (not HOME, the factory
  home, the rest of the area or its uv cache) and writes only the venv and its own temp folder.
- Where it runs: uv works in a STAGING clone of the same commit, in a fresh folder under the per-user temp folder
  (getconf DARWIN_USER_TEMP_DIR; no session can write there), and installs into the work clone's .venv
  (UV_PROJECT_ENVIRONMENT). uv looks for a workspace root in every folder above the project; above work/<id> is the
  area, whose own pyproject.toml is the owner's working tree and must never claim (or break) the clone. A pyproject.toml,
  uv.toml or .python-version in any folder above the staging folder refuses the step.
- Under sandbox-exec (lib/sandbox.py, network=<port>): outbound TCP only to the factory's own CONNECT proxy
  (lib/egress.py, on 127.0.0.1 while step 1 runs; uv finds it through HTTPS_PROXY/ALL_PROXY), which tunnels only to
  port 443 of hosts named in uv.lock, at a public address it resolved and checked itself; no DNS, no unix socket.
  Writes only the staging folder, the clone's .venv, the area's own uv cache (<area>/.factory/cache/uv, never shared
  with another area) and a temp folder; reads only the system folders, python3's, the uv binary, those folders; no mach-lookup, no launchers; anything left running
  is killed. A clean env: uv uses the factory's own python3 (no download, nothing under HOME) and copies files into the
  .venv (no links into the cache, so nothing a session writes there reaches the cache).
- Its output goes to a log file in the item's runs/ folder, never to a session. A failure (exit code, the time limit:
  setting prepare_seconds, default 600) holds the item `stuck` with the log's path; nothing retries it.
- keeps_working's checkout (amended 2026-12-20, option A, keeps_args/keeps_step/lock_hold): prepared the same way from a staging clone of the
  checked commit, so the site's checks run there; a change to the prepare set waits for a person's approval first.
- The prepare set (PREPARE_NAMES, plus files a pyproject.toml or hatch.toml names as build hooks or backend path; names
  compared ignoring case): with `prepare:` set, an
  item whose diff touches it is a RED merge (red_paths, asked through lib/redpaths.py); site-approve shows that part of the diff first.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
import time
import tomllib
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PurePosixPath

_spec = importlib.util.spec_from_file_location("egress", Path(__file__).resolve().parent / "egress.py")
egress = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(egress)

PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
PREPARE_NAMES = ("pyproject.toml", "uv.lock", "uv.toml", ".python-version", "setup.py", "setup.cfg", "hatch.toml")
ABOVE = ("pyproject.toml", "uv.toml", ".python-version")  # what uv reads in a folder above the project


def cache_dir(site_dir):
    """The area's own uv cache: written only by its prepare step, never by a session (outside work/)."""
    return Path(site_dir) / "cache" / "uv"


def python_env(python_dir):
    """uv's Python settings for steps 1 and 2: never a download. With the owner's managed-Python folder (sandbox.
    managed_python_dir, read-only here): managed first, then the system's; without it: the system's only (as before)."""
    if python_dir:
        return {"UV_PYTHON_INSTALL_DIR": str(python_dir), "UV_PYTHON_PREFERENCE": "managed", "UV_PYTHON_DOWNLOADS": "never"}
    return {"UV_PYTHON_PREFERENCE": "only-system", "UV_PYTHON_DOWNLOADS": "never"}


def env(shell, tmp, cache, venv, path_value, python_dir=""):
    """The prepare step's env: nothing from the caller. HOME is the area's shell (no user config, no keys)."""
    return {
        "PATH": path_value, "HOME": str(shell), "TMPDIR": str(tmp), "LC_ALL": "C",
        "UV_CACHE_DIR": str(cache), "UV_PROJECT_ENVIRONMENT": str(venv), "UV_NO_BUILD": "1",
        **python_env(python_dir), "UV_LINK_MODE": "copy", "UV_NO_PROGRESS": "1",
        # uv 0.14+ verifies TLS with macOS's own verifier by default, which needs mach-lookup to trustd (denied here: the
        # profile stays closed). The Mozilla roots bundled with uv work in the sandbox; older uv ignores the variable.
        "UV_TLS_CA_STORE": "bundled",
    }  # fmt: skip


PIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+*<>=!~-]*")  # a Python request we pass to uv (never a path or odd characters)


def pinned_version(text):
    """The first request in a .python-version file (blank lines and # lines skipped), or ''."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return ""


def python_missing(version, sandbox, pydir=""):
    """Preflight for factory-setup: '' if a Python for `version` (a .python-version request) is found the way the prepare
    step finds it (uv python find --no-python-downloads, the same env: managed folder first, then the system's), else one
    line saying which version is needed and the owner's step. `pydir`: the area's saved managed folder (wall.python_dir). Runs outside every sandbox in an empty temp folder."""
    version = pinned_version(version)
    if not version:
        return ""
    if not PIN.fullmatch(version):
        return f"the repo's .python-version holds {version[:40]!r}, which is not a Python version: fix it on main"
    uv = uv_binary()
    if not uv:
        return "no `uv` on PATH (install uv, e.g. brew install uv): prepare needs it"
    tmp = Path(tempfile.mkdtemp(prefix="factory-pycheck-")).resolve()
    try:
        e = {"PATH": ":".join(dict.fromkeys([*sandbox.tool_dirs(), *sandbox.SYSTEM_PATH])), "HOME": str(tmp), "LC_ALL": "C",
             "UV_CACHE_DIR": str(tmp / "cache"), "UV_NO_CONFIG": "1", **python_env(pydir)}  # fmt: skip
        try:
            r = subprocess.run([uv, "python", "find", "--no-python-downloads", version], capture_output=True, env=e, cwd=tmp,
                               timeout=60, check=False, stdin=subprocess.DEVNULL)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired):
            return f"could not ask uv for Python {version}: run `uv python find {version}` yourself"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode == 0:
        return ""
    do = f"uv python install {version}" if re.fullmatch(r"[0-9][0-9.]*", version) else f"uv python install <a version matching {version}>"
    return f"the repo needs Python {version} and none was found (uv's managed folder, then the system's): as the owner run `{do}`, then run factory-setup again"


def uv_binary():
    """The real path of the first `uv` on the factory's PATH, or ''."""
    found = shutil.which("uv")
    return str(Path(found).resolve()) if found else ""


def staging_root():
    """The per-user temp folder (no session writes it: the wall's denyWrite), else '' (refused)."""
    try:
        r = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    p = r.stdout.strip()
    return str(Path(p).resolve()) if r.returncode == 0 and p.startswith("/") and Path(p).is_dir() else ""


def project_files_above(folder):
    """Project files uv would read in a folder above `folder` (it walks up to /), as paths."""
    return [str(d / n) for d in Path(folder).parents for n in ABOVE if os.path.lexists(d / n)]


OLD_ARCHIVE = re.compile(r"(?P<id>.+)-work(?:-\d+)?\.tar\.gz")  # an item's clone archive from before item 21 (lib/items.py)


def factory_made(e, valid, stop=""):
    """What the factory itself leaves in work/ (site-run, item-check, proposals and the wall check only make work/ and
    work/<id>/; sessions that start in work/ write nothing of their own there): an item's clone (a plain folder named
    by an item id), an old clone archive, Finder's .DS_Store (a person looking at the folder), and a .claude/ folder
    (Claude Code may make one in a session's working folder; uv never reads it), and the stop file site-new writes
    (work/pyproject.toml, wall.STOP_FILE: `stop` is its exact text), nothing else of that name."""
    if e.is_symlink():
        return False
    if e.name == "pyproject.toml":
        return bool(stop) and e.is_file() and e.read_text(encoding="utf-8", errors="replace") == stop
    if e.is_dir():
        return e.name == ".claude" or valid(e.name)
    m = OLD_ARCHIVE.fullmatch(e.name)
    return e.is_file() and (e.name == ".DS_Store" or bool(m and valid(m.group("id"))))


def stray(site_dir, valid, stop=""):
    """Entries of work/ the factory did not make (factory_made), and project files in .factory/ itself: a session may
    write work/ (never .factory/). Never removed here: the caller holds the item stuck."""
    work, out = Path(site_dir) / "work", []
    for e in sorted(work.iterdir()) if work.is_dir() else []:
        if not factory_made(e, valid, stop):
            out.append(str(e))
    out += [str(Path(site_dir) / n) for n in ABOVE if os.path.lexists(Path(site_dir) / n)]
    return out


def argv_of(argv):
    """The argv run: the approved one, plus --no-install-workspace (the repo's own packages are never built)."""
    return [*argv[1:], *([] if "--no-install-workspace" in argv else ["--no-install-workspace"])]


def _norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def members(staging):
    """(the repo's own packages uv.lock installs editable: [path relative to the repo], why not) . why: a member's build
    backend (each name in its build-system.requires, setuptools if it has none) is not pinned by hash in uv.lock (a
    package from an index, with a sha256 for every file). Built from the venv the lock installed (no build isolation),
    so the backend that runs is exactly the hashed one."""
    try:
        lock = tomllib.loads((Path(staging) / "uv.lock").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return [], ""  # no readable lock: `uv sync --frozen` itself refuses, with its own message in the log
    pkgs = {_norm(str(x.get("name", ""))): x for x in lock.get("package") or [] if isinstance(x, dict)}
    out = []
    for x in pkgs.values():
        path = (x.get("source") or {}).get("editable") if isinstance(x.get("source"), dict) else None
        if not isinstance(path, str):
            continue
        try:
            bs = tomllib.loads((Path(staging) / path / "pyproject.toml").read_text(encoding="utf-8")).get("build-system")
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            bs = None
        reqs = (bs or {}).get("requires") if isinstance(bs, dict) else None
        for req in reqs if isinstance(reqs, list) else ["setuptools"]:
            name = _norm(re.match(r"\s*([A-Za-z0-9._-]*)", str(req)).group(1))
            got = pkgs.get(name) or {}
            files = [*(got.get("wheels") or []), *([got["sdist"]] if got.get("sdist") else [])]
            pinned = "registry" in (got.get("source") or {}) and files and all(str(f.get("hash", "")).startswith("sha256:") for f in files)
            if not pinned:
                return [], (f"the build backend {req!r} of {x.get('name')} ({path}) is not pinned by hash in uv.lock: add it (and"
                            " `editables` for hatchling) to a dependency group the prepare command installs")  # fmt: skip
        out.append(path)
    return sorted(out), ""


def install(argv, clone, staging, *, sandbox, shell, cache, tmp, log, hidden, timeout, swept=None, left=None, on_start=None, pydir="",
            what="a clone of the trusted main"):  # fmt: skip
    """Run the prepare argv in `staging` (a clone of the same commit), installing into clone/.venv; then build the repo's
    own packages (members()) editable from the clone, with no network and no build isolation. Output to `log`.
    Returns '' when it passed, else why not (one line). RuntimeError if the sandbox cannot start."""
    uv = uv_binary()
    if not uv:
        return "not run: no `uv` on the factory's PATH (install uv, e.g. brew install uv)"
    if bad := sandbox.home_tools():
        return f"not run: {sandbox.HOME_TOOL_MSG} ({'; '.join(bad)})"
    if above := project_files_above(staging):
        return f"not run: uv would read {above[0]} above the staging folder: move it away"
    venv = Path(clone) / ".venv"
    if os.path.lexists(venv):
        return f"not run: {venv} already exists (the trusted main must not hold a .venv)"
    own, why = members(staging)
    if why:
        return f"not run: {why}"
    for d in (cache, tmp):
        Path(d).mkdir(parents=True, exist_ok=True)
    # pydir: uv's managed-Python folder, as site-new saved it (wall.python_dir); '' = as before (the system's python3 only)
    e = env(shell, tmp, cache, venv, ":".join(dict.fromkeys([*sandbox.tool_dirs(), *sandbox.SYSTEM_PATH])), pydir)
    pyread = [pydir] if pydir else []  # read-only in both steps: never in a write list
    Path(log).parent.mkdir(parents=True, exist_ok=True)
    text = [b""]

    def go(cmd, write, read, cwd, env_, net, shown):
        code, out = sandbox.run(cmd, write=write, read=read, hidden=hidden, cwd=cwd, env=env_, timeout=timeout,
                                swept=swept, left=left, on_start=on_start, network=net)  # fmt: skip
        where = "network: only through the factory's proxy (port 443, hosts in uv.lock)" if net else "no network"
        text[0] += f"$ {shown}\n({what}, outside the wall, {where}; into {venv})\n\n".encode()
        text[0] += out + f"\n(exit {'timeout' if code is None else code})\n\n".encode()
        Path(log).write_bytes(text[0])
        if code == 0:
            return ""
        if code is None:
            return f"timed out after {timeout} seconds"
        if m := re.search(rb"No interpreter found for Python ([<>=!~0-9][^\s,]*)", out):
            v = m.group(1).decode()
            at = f"uv's managed folder {pydir}" if pydir else "uv's managed folder (none found)"
            do = f"uv python install {v}" if re.fullmatch(r"[0-9][0-9.]*", v) else f"uv python install <a version matching {v}>"
            return f"exit {code}: no Python {v} in {at} or the system's; as the owner run `{do}` (the factory never downloads one)"
        return f"exit {code}"

    shown = f"uv {' '.join(argv_of(argv))}"
    try:
        hosts = egress.lock_hosts((Path(staging) / "uv.lock").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        hosts = set()  # no lock: `uv sync --frozen` refuses by itself
    with egress.Proxy(hosts) as px:  # the only way out: lib/egress.py (CONNECT to 443, uv.lock hosts, public addresses)
        url = f"http://127.0.0.1:{px.port}"
        e1 = {**e, **{k: url for k in PROXY_VARS}, "NO_PROXY": "", "no_proxy": ""}
        why = go([uv, *argv_of(argv)], [staging, venv, cache, tmp], [uv, staging, *pyread], staging, e1, px.port, shown)
    text[0] += "".join(f"proxy: {x}\n" for x in px.lines()).encode() + b"\n"
    Path(log).write_bytes(text[0])
    if why:
        return why
    return build_own(own, clone, venv, Path(staging).parent / "build", uv, sandbox, go, pydir) if own else ""


# Runs in the venv's python with cwd = the package's folder: the PEP 660 hook of its own build backend (from the venv,
# installed from uv.lock with sha256 checked), no build isolation, so nothing is fetched. Prints the wheel's name.
PEP660 = """import importlib, os, sys, tomllib
bs = tomllib.load(open("pyproject.toml", "rb")).get("build-system") or {}
for p in reversed(bs.get("backend-path") or []):
    sys.path.insert(0, os.path.abspath(p))
mod, _, attr = (bs.get("build-backend") or "setuptools.build_meta:__legacy__").partition(":")
backend = importlib.import_module(mod)
for a in attr.split(".") if attr else []:
    backend = getattr(backend, a)
print(backend.build_editable(sys.argv[1]))
"""


# Runs in the venv's python, in the sandbox: record each installed package as an editable install of its folder in the
# clone (PEP 610 direct_url.json), as pip and uv do for `-e`. Args: pairs of (dist-info folder name, the package's folder).
# uv's own freshness file (uv_cache.json) is not copied: `uv sync`/`uv run` in the clone would rebuild them, so checks
# inside the wall run `uv run --no-sync ...` or `.venv/bin/...`.
MARK = """import json, sys, sysconfig
from pathlib import Path
sp = Path(sysconfig.get_paths()["purelib"])
for name, src in zip(sys.argv[1::2], sys.argv[2::2]):
    (sp / name / "direct_url.json").write_text(json.dumps({"url": Path(src).as_uri(), "dir_info": {"editable": True}}))
    print(name, "->", Path(src).as_uri())
"""


def build_own(own, clone, venv, build, uv, sandbox, go, pydir=""):
    """Step 2: build the repo's own packages editable and install them into the venv. No network; reads only the system,
    python3, uv, the work clone and the venv; writes only the venv and `build` (its own HOME, temp folder and a throwaway
    uv cache: never the area's cache, so a build hook cannot poison what later items install). The backend runs with
    cwd = the package in the work clone (the editable install points there); uv only installs the built wheels, from a
    folder under the per-user temp folder, so nothing walks up to the area's own pyproject.toml."""
    wheels = build / "wheels"
    for d in (wheels, build / "home", build / "tmp", build / "cache"):
        d.mkdir(parents=True, exist_ok=True)
    e = {
        "PATH": ":".join(dict.fromkeys([*sandbox.tool_dirs(), *sandbox.SYSTEM_PATH])), "HOME": str(build / "home"),
        "TMPDIR": str(build / "tmp"), "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1", "UV_CACHE_DIR": str(build / "cache"),
        "UV_NO_BUILD": "1", **python_env(pydir), "UV_LINK_MODE": "copy", "UV_NO_PROGRESS": "1", "UV_NO_CONFIG": "1",
    }  # fmt: skip
    pyread = [pydir] if pydir else []  # the venv's python links into it: read-only
    py = str(Path(venv, "bin", "python"))  # the venv's python: every call below passes -I (or is uv's --python)
    # a backend may run a program its own package installed (uv_build runs `uv-build`), as in an activated environment
    hook = {**e, "PATH": f"{Path(venv, 'bin')}:{e['PATH']}"}
    built = []  # (dist-info folder name, the package's folder in the clone)
    for i, rel in enumerate(own):
        where, out = Path(clone) / rel, wheels / str(i)
        out.mkdir()
        if why := go([py, "-I", "-c", PEP660, str(out)], [venv, build], [clone, *pyread], where, hook, False,
                     f"build_editable of {rel} (its backend from the venv, cwd {where})"):  # fmt: skip
            return why
        whl = sorted(out.glob("*.whl"))
        if len(whl) != 1:
            return f"the build of {rel} made {len(whl)} wheels, not one"
        built.append(("-".join(whl[0].name.split("-")[:2]) + ".dist-info", str(where)))
    cmd = [uv, "pip", "install", "--python", py, "--offline", "--no-index", "--no-deps", "--no-config",
           *(str(w) for w in sorted(wheels.glob("*/*.whl")))]  # fmt: skip
    if why := go(cmd, [venv, build], [uv, *pyread], build, e, False, " ".join(["uv", *cmd[1:]])):
        return why
    return go([py, "-I", "-c", MARK, *(x for b in built for x in b)], [venv, build], [clone, *pyread], build, e, False,
              "mark them as editable installs of the clone (PEP 610)")  # fmt: skip


def _untouched(sr, run, repo, work):
    """'' when the work clone is still a fresh clone of the trusted main, else why not. Returns (why, HEAD)."""
    _, head = sr.sgit(run, work, "rev-parse", "--verify", "HEAD^{commit}", write=[work])
    head = (head.decode("utf-8", "replace").split() or [""])[-1]
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        return "cannot read the clone's HEAD", ""
    if sr.git(repo, "merge-base", "--is-ancestor", head, "refs/heads/main", check=False).returncode != 0:
        return f"the clone's HEAD {head[:10]} is not on the trusted main", ""
    _, extra = sr.sgit(run, work, "status", "--porcelain", "--ignored", "--untracked-files=all", write=[work])
    return ("the clone holds files git did not put there" if extra.strip() else ""), head


def step(sr, run, repo, work):
    """site-run's prepare step on the fresh clone `work` (sr: the site-run module: its sgit, git, event, sandbox,
    hidden, finish_row, records, lock, config, JOURNAL). A failure is a RuntimeError (held stuck, the log named)."""
    t0, s, cmd = time.monotonic(), datetime.now(UTC), " ".join(run.prepare)
    log = run.home / "runs" / f"{run.item}-prepare-{s.strftime(sr.records.STAMP)}.log"
    sr.event(run.site, run.item, "building", f"prepare: {cmd} in a fresh clone of main (outside the wall)", actor="finisher")
    why, head = _untouched(sr, run, repo, work)
    if not why and (bad := stray(run.site_dir, sr.lock.valid, sr.wall.STOP_FILE)):
        why = f"{bad[0]} is not an item's clone (a session may have left it): move it into .factory/archive/, then run again"
    root = staging_root() if not why else ""
    why = why or ("" if root else "no per-user temp folder (getconf DARWIN_USER_TEMP_DIR) for the staging clone")
    staging = Path(tempfile.mkdtemp(prefix="factory-prepare-", dir=root)).resolve() if not why else None
    try:
        if staging:
            src = staging / "src"
            src.mkdir()
            clone = ("clone", "-q", "--no-local", "--no-hardlinks", "--template=", "-b", "main", str(repo), ".")
            sr.sgit(run, src, *clone, write=[src], read=[repo])
            sr.sgit(run, src, "checkout", "-q", "--detach", head, write=[src])
            why = _install(sr, run, work, src, log)
    finally:
        if staging:
            shutil.rmtree(staging, ignore_errors=True)
    run.prepare_log = str(log) if log.is_file() else ""
    sr.finish_row(run, "prepare", t0, s, f"failed: {why}" if why else "ok")
    if why:
        raise RuntimeError(f"prepare `{cmd}` failed: {why}" + (f"; its log: {log}" if run.prepare_log else ""))


def keeps_step(sr, run, repo, ref, checkout, scratch):
    """The prepare step on keeps_working's checkout of `ref` (decision 2026-12-18-prepare-step, amended 2026-12-20, option A):
    the same sandbox, proxy and area cache as on the work clone, from a staging clone of the same commit in `scratch` (made
    under staging_root()), into checkout/.venv; then keeps_working runs there with no network. The caller (site-run) first
    holds an item whose change touches the prepare set until a person approves that commit (site-approve --red): only then
    is it prepared from the item's own lock. A failure is a RuntimeError (held stuck, the log named)."""
    t0, s, cmd = time.monotonic(), datetime.now(UTC), " ".join(run.prepare)
    log = run.home / "runs" / f"{run.item}-keeps-prepare-{s.strftime(sr.records.STAMP)}.log"
    src = Path(scratch) / "src"
    src.mkdir()
    for step_ in (["init", "-q", "."], ["fetch", "-q", "--no-tags", str(repo), ref], ["checkout", "-q", "FETCH_HEAD"]):
        sr.sgit(run, src, *step_, write=[src], read=[repo])
    why = install(
        run.prepare, checkout, src, sandbox=sr.sandbox, shell=run.site_dir / "shell", cache=cache_dir(run.site_dir),
        tmp=Path(scratch) / "prepare-tmp", log=log, pydir=sr.wall.python_dir(run.site_dir), hidden=sr.hidden(run.site_dir),
        timeout=int(sr.config(run.site, "prepare_seconds")), swept=run.swept, left=run.left, on_start=sr.JOURNAL and sr.JOURNAL.child,
        what=f"a checkout of {ref} for keeps_working",
    )  # fmt: skip
    sr.finish_row(run, "prepare (keeps_working)", t0, s, f"failed: {why}" if why else "ok")
    if why:
        raise RuntimeError(f"prepare `{cmd}` for keeps_working failed: {why}" + (f"; its log: {log}" if log.is_file() else ""))


def keeps_args(sr, run, repo, ref, shell, commands):
    """keeps.failure's extra arguments: with the area's `prepare:` set (and commands to run), keeps_working's checkout is
    prepared first (keeps_step) in a folder under staging_root(), and the commands may read the factory's python; {} else."""
    if not (run and run.prepare and commands):
        return {}
    root = staging_root()
    if not root:
        raise RuntimeError("no per-user temp folder (getconf DARWIN_USER_TEMP_DIR) for keeps_working's prepared checkout")
    return {
        "prepare": partial(keeps_step, sr, run, repo, ref),
        "root": root,
        "extra_read": [d for d in [sr.wall.python_dir(Path(shell).parent)] if d],
    }


def lock_hold(sr, run, j, repo, site, item_id, tip):
    """Before keeps_working (amended 2026-12-20): when it would prepare `tip` from the item's own lock (the change touches the
    prepare set) and no person approved that commit (site-approve --red writes items/<id>/prepare-approved), the item is held
    needs-approval with prepare_wait=tip; returns run.hold's result. Else None."""
    if not (tip and run.prepare and run.pol and run.pol[2]) or sr.roles.prepare_approved(run.home, tip):
        return None
    out, ref = (lambda *a: sr.git(repo, *a).stdout), f"refs/factory/{item_id}"
    base = out("merge-base", "refs/heads/main", ref).decode().strip()
    paths = [c[0] for c in sr.denypaths.changes(out, base, ref)]
    red = dict(sr.redpaths.groups(paths, run.finish, run.prepare, out, base, ref)).get("prepare", [])
    if not red:
        return None
    j.set(prepare_wait=tip)
    clear, shown = f"site-approve {site} {item_id}", ", ".join(red[:5])
    run.waiting = f"keeps_working (red; touches the prepare set: {shown}): run `{clear}`, then `site-run {site} {item_id}`"
    print(f"Clear it with:  {clear}\nthen run:  site-run {site} {item_id}")
    return run.hold(
        "needs-approval",
        f"the change touches the prepare set ({shown}): keeps_working prepares from its lock only after a person approves it; "
        f"waiting for `{clear}`",
        f"needs approval: {item_id} changes the prepare set, so its checks wait. Clear it with: {clear}",
    )


def resume_held(j, home, site, item_id, die, approved, unhold):
    """A site-run of an item held needs-approval: only one held by lock_hold (prepare_wait) whose commit a person approved
    resumes (checking-work is redone, keeps_working prepares from the item's lock); every other one dies (site-approve)."""
    wait = j.get("prepare_wait")
    if not wait:
        die(f"{item_id} is held needs-approval: a person approves it first with  site-approve {site} {item_id}")
    if not approved(home, wait):
        die(f"{item_id} is held needs-approval (its change touches the prepare set): a person approves it first with  "
            f"site-approve {site} {item_id}")  # fmt: skip
    unhold()
    j.set(prepare_wait="")  # a later hold (the red merge) is site-approve's usual one


def _install(sr, run, work, src, log):
    return install(
        run.prepare, work, src, sandbox=sr.sandbox, shell=run.site_dir / "shell", cache=cache_dir(run.site_dir),
        tmp=run.tmp / "prepare", log=log, pydir=sr.wall.python_dir(run.site_dir), hidden=sr.hidden(run.site_dir), timeout=int(sr.config(run.site, "prepare_seconds")),
        swept=run.swept, left=run.left, on_start=sr.JOURNAL and sr.JOURNAL.child,
    )  # fmt: skip


# ---------------------------------------------------------------- the prepare set: a change to it is a RED merge


def _hooks(hatch):
    """Hook files a hatch config (pyproject's [tool.hatch] or a hatch.toml) names: every hook's `path`, and
    hatch_build.py for a custom hook with no path."""
    out = []
    targets = (hatch.get("build") or {}).get("targets") or {}
    tables = [(hatch.get("build") or {}).get("hooks"), (hatch.get("metadata") or {}).get("hooks")]
    tables += [(tgt or {}).get("hooks") for tgt in (targets.values() if isinstance(targets, dict) else []) if isinstance(tgt, dict)]
    for hooks in tables:
        for name, h in hooks.items() if isinstance(hooks, dict) else []:
            if isinstance(h, dict):
                out.append(h.get("path") or ("hatch_build.py" if name == "custom" else ""))
    return out


def _named(text, folder, hatch_toml=False):
    """Paths a pyproject.toml (or a hatch.toml) names as build code: build-system backend-path, and every hatch hook
    file. Relative to the repo's root. An unreadable file names nothing (its own change is red)."""
    try:
        d = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        return []
    if hatch_toml:
        out = _hooks(d)
    else:
        out = list((d.get("build-system") or {}).get("backend-path") or [])
        out += _hooks((d.get("tool") or {}).get("hatch") or {})
    base = PurePosixPath(folder)
    return [str(base / p) for p in out if isinstance(p, str) and p.strip()]


def red_paths(git_out, base, ref, changes):
    """The changed paths (changes: [(path, ...)] from lib/denypaths.py) in the prepare set, between base and ref.
    git_out(*args) -> bytes, in the trusted repo. Hooks named by any pyproject.toml or hatch.toml on either side count.
    Names are compared ignoring case (macOS file systems do)."""
    paths = [c[0] for c in changes]
    named = []
    for side in (base, ref):
        for p in git_out("ls-tree", "-r", "-z", "--name-only", side).decode("utf-8", "surrogateescape").split("\0"):
            low = PurePosixPath(p).name.lower()
            if low in ("pyproject.toml", "hatch.toml"):
                text = git_out("cat-file", "blob", f"{side}:{p}").decode("utf-8", "replace")
                named += _named(text, str(PurePosixPath(p).parent), hatch_toml=low == "hatch.toml")
    hooks = {str(PurePosixPath(os.path.normpath(n))).lower() for n in named}
    return [p for p in paths if PurePosixPath(p).name.lower() in PREPARE_NAMES
            or p.lower() in hooks or any(p.lower().startswith(h + "/") for h in hooks)]  # fmt: skip
