"""The prepare step: installs a repository's locked packages (`uv sync --frozen`) into the .venv of a session's clone before the
session starts, so that the repository's tests run in the session's sandbox, which has no network. Standard library only.
delivery/session.py calls install() for a role that runs the tests, when the repository has a uv.lock.

Guard rails (tested in tests/test_lib_prepare.sh and tests/test_lib_prepare_uv.sh):
- Only on a fresh clone of the default branch: the session runner calls install() right after `git clone`, before the ticket's
  branch is checked out and before any session has touched the clone.
- The argv is the session runner's own (PREPARE in delivery/session.py); `--no-install-workspace` is always added. The uv binary is
  the first `uv` on the factory's own PATH; nothing comes from the ticket or the session.
- Third-party packages: wheels only (UV_NO_BUILD=1; `uv sync ... --no-install-workspace`). A dependency that has only
  an sdist (or is a local source tree that is not a workspace member) fails the step.
- The repo's own packages: every package uv.lock installs editable is then
  built (build_own) by its own PEP 660 hook, run with the venv's python in the work clone, NO network and no build
  isolation, so the backend is the one in the venv, installed from uv.lock with its sha256 checked; uv then installs
  the wheels. Each member's build-system.requires must be in uv.lock from an index with a hash for every file, else the
  step refuses. That step reads only the system, python3, uv, the clone and the venv (not HOME, the factory
  home, the rest of the area or its uv cache) and writes only the venv and its own temp folder.
- Where it runs: uv works in a STAGING clone of the same commit, in a fresh folder under the per-user temp folder
  (getconf DARWIN_USER_TEMP_DIR; no session can write there), and installs into the work clone's .venv
  (UV_PROJECT_ENVIRONMENT). uv looks for a workspace root in every folder above the project, and no file there may claim (or
  break) the clone: a pyproject.toml, uv.toml or .python-version in any folder above the staging folder refuses the step.
- Under sandbox-exec (lib/sandbox.py, network=<port>): outbound TCP only to the factory's own CONNECT proxy
  (lib/egress.py, on 127.0.0.1 while step 1 runs; uv finds it through HTTPS_PROXY/ALL_PROXY), which tunnels only to
  port 443 of hosts named in uv.lock, at a public address it resolved and checked itself; no DNS, no unix socket.
  Writes only the staging folder, the clone's .venv, the area's own uv cache (<area>/.factory/cache/uv, never shared
  with another area) and a temp folder; reads only the system folders, python3's, the uv binary, those folders; no mach-lookup,
  no launchers; anything left running is killed. A clean env: uv uses the factory's own python3 (no download, nothing under HOME)
  and copies files into the .venv (no links into the cache, so nothing a session writes there reaches the cache).
- Its output goes to a log file in the session's folder, never to a session. install() returns why it failed (exit code, time
  limit), and the session is then not started.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

_spec = importlib.util.spec_from_file_location("egress", Path(__file__).resolve().parent / "egress.py")
egress = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(egress)

PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
ABOVE = ("pyproject.toml", "uv.toml", ".python-version")  # what uv reads in a folder above the project


def cache_dir(site_dir):
    """The area's own uv cache: written only by its prepare step, never by a session (outside work/)."""
    return Path(site_dir) / "cache" / "uv"


def python_env(python_dir):
    """uv's Python settings for steps 1 and 2: never a download. With uv's managed-Python folder (wall.python_dir,
    read-only here): managed first, then the system's; without it: the system's only."""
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
    # pydir: uv's managed-Python folder (wall.python_dir); '' = the system's python3 only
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
    uv cache: never the area's cache, so a build hook cannot poison what later sessions install). The backend runs with
    cwd = the package in the work clone (the editable install points there); uv only installs the built wheels, from a
    folder under the per-user temp folder."""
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
