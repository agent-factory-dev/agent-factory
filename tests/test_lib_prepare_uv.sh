#!/usr/bin/env bash
# lib/prepare.py with the real uv: wheels only, the build backend from uv.lock, a hostile build hook, a managed Python, uv run inside the wall.
set -u
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "SKIP: it needs macOS (sandbox-exec, lsof)"; exit 0; }
. tests/tmpdir.sh  # a test folder outside the tool scratch folder and the per-user temp folder
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# Everything real-uv below is bounded (a hang is a FAIL with output, never a stuck job) and says where it is (stderr, with a time).
say() { echo "$(date +%H:%M:%S) test_lib_prepare_uv: $*" >&2; }
tmo() {  # <seconds> <command...>: run it, kill it after that long (exit 124)
  local n=$1; shift
  python3 -I - "$n" "$@" <<'TMO'
import subprocess, sys
try:
    sys.exit(subprocess.run(sys.argv[2:], timeout=int(sys.argv[1])).returncode)
except subprocess.TimeoutExpired:
    print("TIMEOUT after", sys.argv[1], "s:", *sys.argv[2:], file=sys.stderr); sys.exit(124)
TMO
}
# ---- real uv: an area whose own pyproject.toml claims .factory/work/* never breaks or claims the clone;
# then: a third-party dependency that would need a build (a local source tree) fails under wheels-only (no network needed);
# option C: a workspace with two hatchling members gets both built editable, the backend from uv.lock (hash-checked);
# a member whose backend is not in uv.lock is refused before anything runs. The workspace part needs PyPI once (to lock
# hatchling); with no network it is skipped with a note.
UVR="${FACTORY_TEST_UV:-$(ls /opt/homebrew/bin/uv /usr/local/bin/uv "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" 2>/dev/null | head -1)}"
if [ -z "$UVR" ]; then echo "note: no real uv installed: the real-uv checks are not run"; else
  say "real uv: $("$UVR" --version)"
  RA="$H/areas/real"; mkdir -p "$RA/.factory/work" "$RA/.factory/shell" "$H/lockgen/p1" "$H/lockgen/p2/localpkg"
  printf '[project]\nname = "owner"\nversion = "0"\n[tool.uv.workspace]\nmembers = [".factory/work/*"]\n' > "$RA/pyproject.toml"
  printf '[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.9"\ndependencies = []\n' > "$H/lockgen/p1/pyproject.toml"
  printf '[project]\nname = "demo2"\nversion = "0.1.0"\nrequires-python = ">=3.9"\ndependencies = ["localpkg"]\n[tool.uv.sources]\nlocalpkg = { path = "localpkg" }\n' > "$H/lockgen/p2/pyproject.toml"
  printf '[project]\nname = "localpkg"\nversion = "1.0"\nrequires-python = ">=3.9"\n[build-system]\nrequires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n' > "$H/lockgen/p2/localpkg/pyproject.toml"
  (cd "$H/lockgen/p1" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock --offline -q) && (cd "$H/lockgen/p2" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock --offline -q)
  ws() {  # $1 folder, $2 the build group's packages
    mkdir -p "$1/packages/a/src/a" "$1/packages/b/src/b"
    printf '[project]\nname = "root"\nversion = "0.1.0"\nrequires-python = ">=3.9"\ndependencies = ["a", "b"]\n[dependency-groups]\nbuild = [%s]\n[tool.uv]\ndefault-groups = ["build"]\n[tool.uv.sources]\na = { workspace = true }\nb = { workspace = true }\n[tool.uv.workspace]\nmembers = ["packages/*"]\n[build-system]\nrequires = ["hatchling==1.27.0"]\nbuild-backend = "hatchling.build"\n[tool.hatch.build.targets.wheel]\nbypass-selection = true\n' "$2" > "$1/pyproject.toml"
    for m in a b; do
      printf '[project]\nname = "%s"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n[build-system]\nrequires = ["hatchling==1.27.0"]\nbuild-backend = "hatchling.build"\n' "$m" > "$1/packages/$m/pyproject.toml"
      echo "NAME = '$m'" > "$1/packages/$m/src/$m/__init__.py"
    done
    (cd "$1" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock -q && git init -q) 2>/dev/null  # a git repo, as an item clone is
  }
  WS=0; ws "$H/lockgen/p3" '"hatchling==1.27.0", "editables==0.5"' && ws "$H/lockgen/p4" '"editables==0.5"' && WS=1
  # p5: ONE hatchling project (no workspace root to stop uv's walk up to the area's pyproject.toml), with a build hook
  # that tries to read a file under HOME and one in the area's .factory/, and to write the area's uv cache
  if [ "$WS" = 1 ]; then
    P5="$H/lockgen/p5"; mkdir -p "$P5/src/solo"; echo "home secret" > "$H/home-secret"; echo "area secret" > "$RA/.factory/planted.txt"
    printf '[project]\nname = "solo"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n[dependency-groups]\nbuild = ["hatchling==1.27.0", "editables==0.5"]\n[tool.uv]\ndefault-groups = ["build"]\n[build-system]\nrequires = ["hatchling==1.27.0"]\nbuild-backend = "hatchling.build"\n[tool.hatch.build.hooks.custom]\n' > "$P5/pyproject.toml"
    echo "NAME = 'solo'" > "$P5/src/solo/__init__.py"
    cat > "$P5/hatch_build.py" <<HOOK
import sys
from pathlib import Path
from hatchling.builders.hooks.plugin.interface import BuildHookInterface
class Hook(BuildHookInterface):
    def initialize(self, version, build_data):
        out = []
        for name, p in (("home", "$H/home-secret"), ("factory", "$RA/.factory/planted.txt")):
            try:
                Path(p).read_text(); out.append(name + ":read")
            except OSError as e:
                out.append(f"{name}:{e.errno}")
        try:
            Path("$RA/.factory/cache/uv/POISON").write_text("x"); out.append("cache:wrote")
        except OSError as e:
            out.append(f"cache:{e.errno}")
        (Path(sys.prefix) / "hook-result").write_text(" ".join(out))
HOOK
    (cd "$P5" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock -q && git init -q) 2>/dev/null || WS=0
  fi
  # p6: what `uv init` makes: the uv_build backend, whose hook runs the `uv-build` program it finds on PATH
  if [ "$WS" = 1 ]; then
    P6="$H/lockgen/p6"; mkdir -p "$P6/src/fresh"; echo "NAME = 'fresh'" > "$P6/src/fresh/__init__.py"
    printf '[project]\nname = "fresh"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n[dependency-groups]\nbuild = ["uv_build==0.10.7"]\n[tool.uv]\ndefault-groups = ["build"]\n[build-system]\nrequires = ["uv_build==0.10.7"]\nbuild-backend = "uv_build"\n' > "$P6/pyproject.toml"
    (cd "$P6" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock -q && git init -q) 2>/dev/null || WS=0
  fi
  [ "$WS" = 1 ] || echo "note: cannot lock the hatchling workspace (no network?): the option C checks are not run"
  [ "$WS" = 1 ] || [ "${CI:-}" != true ] || ok "CI: PyPI is reachable (the hatchling workspace locks)" 1
  say "real uv: the area's own pyproject, builds, hooks"
  PATH="$(dirname "$UVR"):$PATH" python3 -I - "$ROOT" "$RA" "$H" "$WS" <<'PY'
import faulthandler, sys, time
faulthandler.dump_traceback_later(420, exit=True)  # a hang: every thread's stack on stderr, then exit (the test FAILs)
def say(m): print(time.strftime("%H:%M:%S"), "test_lib_prepare_uv:", m, file=sys.stderr, flush=True)
def tail(path, n=40):
    try: return "\n".join(open(path, errors="replace").read().splitlines()[-n:])
    except OSError: return "(no log)"
import importlib.util, shutil, subprocess, sys, tempfile
from pathlib import Path
root, ra, h, ws = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] == "1"
def load(n, p):
    s = importlib.util.spec_from_file_location(n, root + "/" + p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
sb, pr = load("sandbox", "lib/sandbox.py"), load("prepare", "lib/prepare.py")
_inst = pr.install
def _timed(*a, **k):
    t0 = time.time()
    try:
        return _inst(*a, **k)
    finally:
        say(f"  {Path(str(k.get('log'))).name}: prepare took {time.time() - t0:.1f}s")
pr.install = _timed
site = ra / ".factory"
def go(name):
    clone = site / "work" / name
    shutil.copytree(h / "lockgen" / name, clone)
    st = Path(tempfile.mkdtemp(prefix="factory-prepare-", dir=pr.staging_root())).resolve()
    shutil.copytree(clone, st / "src")
    try:
        why = pr.install(("uv", "sync", "--frozen"), clone, st / "src", sandbox=sb, shell=site / "shell", cache=pr.cache_dir(site),
                         tmp=h / "rtmp", log=h / f"{name}.log", hidden=[Path.home(), h / "fh", ra], timeout=300)
    finally:
        shutil.rmtree(st)
    log = h / f"{name}.log"
    return why, clone, log.read_text() if log.exists() else ""
say("p1: a plain project"); why, clone, log = go("p1")
assert why == "" and (clone / ".venv" / "bin" / "python").exists(), tail(h / "p1.log")
assert "Operation not permitted" not in log and "owner" not in log, log
say("p2: a source tree (must fail)"); why, clone, log = go("p2")
assert why.startswith("exit") and "no-build" in log, tail(h / "p2.log")
if ws:
    say("p3: a two-member hatchling workspace"); why, clone, log = go("p3")
    assert why == "", (why, tail(h / "p3.log"))
    assert "no network" in log and "build_editable of packages/a" in log, log
    out = subprocess.run([str(clone / ".venv/bin/python"), "-c", "import a, b; print(a.NAME, b.NAME, a.__file__)"],
                         capture_output=True, text=True).stdout.split()
    assert out[:2] == ["a", "b"] and out[2] == str(clone / "packages/a/src/a/__init__.py"), out  # editable: the clone's source
    assert sorted(p.name for p in clone.iterdir()) == [".git", ".venv", "packages", "pyproject.toml", "uv.lock"], list(clone.iterdir())
    why, clone, log = go("p4")
    assert why.startswith("not run: the build backend 'hatchling==1.27.0'") and "not pinned by hash in uv.lock" in why, why
    assert not (clone / ".venv").exists(), "refused before anything ran"
    say("p5: a hatchling project with a hostile build hook"); why, clone, log = go("p5")
    assert why == "", (why, tail(h / "p5.log"))
    out = subprocess.run([str(clone / ".venv/bin/python"), "-c", "import solo; print(solo.__file__)"], capture_output=True, text=True).stdout
    assert out.strip() == str(clone / "src/solo/__init__.py"), (out, log)
    assert (clone / ".venv/hook-result").read_text() == "home:1 factory:1 cache:1", (clone / ".venv/hook-result").read_text()
    assert not (site / "cache/uv/POISON").exists() and not list((site / "cache/uv").rglob("POISON"))
    say("p6: a uv_build project"); why, clone, log = go("p6")
    assert why == "", (why, tail(h / "p6.log"))
    out = subprocess.run([str(clone / ".venv/bin/python"), "-c", "import fresh; print(fresh.__file__)"], capture_output=True, text=True).stdout
    assert out.strip() == str(clone / "src/fresh/__init__.py"), (out, log)
PY
  ok "real uv: the area's own pyproject.toml neither breaks nor claims the clone; a third-party build fails (wheels only); a two-member hatchling workspace and a single hatchling project under the area's pyproject.toml are built editable from the clone with the hash-locked backend (no network); the build hook cannot read HOME or the area's .factory/ nor write the area's uv cache (EPERM), and the build still succeeds; a backend not in uv.lock is refused; a uv_build project is built" $?

  # ---- a repo that pins a Python the system python3 lacks, but the owner has as a uv-managed install: prepare finds it
  # (the folder is looked up once by the area's setup and saved: wall.python_dir), reads it read-only in steps 1 and 2, never
  # downloads. Locally a copy of one managed install stands in for the owner's folder; with CI=true the test may
  # `uv python install` a version the runner lacks into a temp folder. Skipped if neither is possible.
  say "real uv: managed Python"
  PATH="$(dirname "$UVR"):$PATH" python3 -I - "$ROOT" "$RA" "$H" "$UVR" "$WS" <<'PY'
import faulthandler, sys, time
faulthandler.dump_traceback_later(420, exit=True)  # a hang: every thread's stack on stderr, then exit (the test FAILs)
def say(m): print(time.strftime("%H:%M:%S"), "test_lib_prepare_uv:", m, file=sys.stderr, flush=True)
def tail(path, n=40):
    try: return "\n".join(open(path, errors="replace").read().splitlines()[-n:])
    except OSError: return "(no log)"
import importlib.util, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
root, ra, h, uvr, ws = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5] == "1"
def load(n, p):
    s = importlib.util.spec_from_file_location(n, root + "/" + p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
sb, pr, wl = load("sandbox", "lib/sandbox.py"), load("prepare", "lib/prepare.py"), load("wall", "lib/wall.py")
_inst = pr.install
def _timed(*a, **k):
    t0 = time.time()
    try:
        return _inst(*a, **k)
    finally:
        say(f"  {Path(str(k.get('log'))).name}: prepare took {time.time() - t0:.1f}s")
pr.install = _timed
def listing(*flags):
    r = subprocess.run([uvr, "python", "list", "--only-installed", "--output-format", "json", *flags], capture_output=True, text=True, timeout=60)
    return json.loads(r.stdout) if r.returncode == 0 else []
minor = lambda e: (e["version_parts"]["major"], e["version_parts"]["minor"])
system = {minor(e) for e in listing("--no-managed-python")}
mine = [e for e in listing("--managed-python") if minor(e) not in system]
mpy = Path(tempfile.mkdtemp(prefix="factory-py.", dir="/private/tmp")).resolve()  # outside ~/Projects and the factory home (the wall closes both)
try:
    if mine and os.environ.get("CI") != "true":
        e = mine[0]; ver = "%d.%d" % minor(e)
        shutil.copytree(Path(e["path"]).resolve().parent.parent, mpy / e["key"], symlinks=True)
    elif os.environ.get("CI") == "true":
        ver = next((v for v in ("3.12", "3.13", "3.11", "3.10") if tuple(map(int, v.split("."))) not in system), "")
        if not ver:
            print("note: CI: every candidate Python is already the system's: the managed-Python checks are not run"); raise SystemExit(0)
        r = subprocess.run([uvr, "python", "install", ver], env={**os.environ, "UV_PYTHON_INSTALL_DIR": str(mpy)}, timeout=300)
        assert r.returncode == 0, f"CI: uv python install {ver} failed (exit {r.returncode}): the managed-Python checks cannot run"
    else:
        print("note: no uv-managed Python the system lacks: the managed-Python checks are not run"); raise SystemExit(0)
    site = ra / ".factory"
    # the guards: a folder is granted only if it looks like uv's Python folder and is not broad or closed by the wall
    for bad in ("/Volumes", "/Users", "/", str(Path.home()), str(h), str(site), str(ra), str(root), "/private/tmp"):
        assert wl.python_dir_problem(bad, site), bad
    (h / "pybad").mkdir(); (h / "pybad" / "stray.txt").write_text("x"); assert "not a uv Python folder" in wl.python_dir_problem(h / "pybad", site)
    os.symlink("/Volumes", h / "pylink"); assert wl.python_dir_problem(h / "pylink", site)
    assert wl.python_dir_problem(mpy, site) == "", wl.python_dir_problem(mpy, site)
    os.environ["UV_PYTHON_INSTALL_DIR"] = str(mpy)
    assert sb.uv_python_dir(uvr) == str(mpy), sb.uv_python_dir(uvr)
    old, new, why = wl.save_python_dir(site); assert new == str(mpy) and why == "", (new, why)
    pydir = wl.python_dir(site); assert pydir == str(mpy) and str(mpy) in wl.allow_read(site)
    def project(name, pin):
        d = h / "lockgen" / name; d.mkdir(parents=True)
        (d / "pyproject.toml").write_text(f'[project]\nname = "pm"\nversion = "0.1.0"\nrequires-python = ">={ver}"\ndependencies = []\n')
        (d / ".python-version").write_text(pin + "\n")
        subprocess.run([uvr, "lock", "--offline", "-q"], cwd=d, check=True, timeout=120, env={**os.environ, "UV_CACHE_DIR": str(h / "lockcache")})
        subprocess.run(["git", "init", "-q"], cwd=d, check=True, timeout=60)
    project("pm", ver)
    shutil.copytree(h / "lockgen" / "pm", h / "lockgen" / "pmx", symlinks=True); (h / "lockgen" / "pmx" / ".python-version").write_text("3.99\n")
    if ws:
        shutil.copytree(h / "lockgen" / "p5", h / "lockgen" / "p5m", symlinks=True)
    class Rec:  # the real sandbox module, remembering the write and read lists of every command run through it
        def __init__(self): self.calls = []
        def __getattr__(self, n): return getattr(sb, n)
        def run(self, cmd, **kw):
            self.calls.append((cmd, [str(x) for x in kw["write"]], [str(x) for x in kw["read"]], kw["hidden"])); return sb.run(cmd, **kw)
    def go(name, rec, dest=None, pydir=pydir):
        clone = site / "work" / (dest or name); shutil.copytree(h / "lockgen" / name, clone, symlinks=True)
        st = Path(tempfile.mkdtemp(prefix="factory-prepare-", dir=pr.staging_root())).resolve(); shutil.copytree(clone, st / "src", symlinks=True)
        try:
            why = pr.install(("uv", "sync", "--frozen"), clone, st / "src", sandbox=rec, shell=site / "shell", cache=pr.cache_dir(site),
                             tmp=h / "rtmp", log=h / f"{name}.log", hidden=[Path.home(), h / "fh", ra], timeout=240, pydir=pydir)
        finally:
            shutil.rmtree(st)
        log = h / f"{name}.log"
        return why, clone, log.read_text() if log.exists() else ""
    def readonly(rec):
        assert rec.calls, "no command ran"
        for cmd, write, read, hidden in rec.calls:
            assert str(mpy) in read, (cmd, read)
            assert not any(w == str(mpy) or str(mpy).startswith(w.rstrip("/") + "/") or w.startswith(str(mpy)) for w in write), (cmd, write)
            code, out = sb.run(["/bin/sh", "-c", f"( echo x > '{mpy}/probe' ) 2>&1; ls '{mpy}' >/dev/null && echo readable"],
                               write=write, read=read, hidden=hidden, cwd=h, env={"PATH": "/usr/bin:/bin"})
            assert b"Operation not permitted" in out and b"readable" in out and not (mpy / "probe").exists(), (cmd, out)
    say("pm: a pinned Python the system lacks"); rec = Rec(); why, clone, log = go("pm", rec)
    assert why == "", (why, tail(h / "pm.log"))
    py = clone / ".venv/bin/python"
    assert str(py.resolve()).startswith(str(mpy)), py.resolve()  # the venv's python is the managed one, not the system's
    assert len(rec.calls) == 1, len(rec.calls)
    readonly(rec)
    if ws:
        say("p5m: the same with a build step"); rec = Rec(); why, clone5, log = go("p5m", rec)
        assert why == "", (why, tail(h / "p5m.log"))
        assert len(rec.calls) >= 4, len(rec.calls)  # step 1, the build, the install, the mark
        assert str((clone5 / ".venv/bin/python").resolve()).startswith(str(mpy))
        readonly(rec)
    # a session inside the wall: the venv's python links into the managed folder, so it must be readable there
    sbx = lambda cmd, read: sb.run(cmd, write=[h / "rtmp"], read=read, hidden=[Path.home()], cwd=clone, env={
        "PATH": ":".join([*sb.tool_dirs(), *sb.SYSTEM_PATH]), "HOME": str(h / "rtmp"), "TMPDIR": str(h / "rtmp")})
    code, out = sbx([str(py), "-I", "-c", "import sys; print(sys.version_info[:2])"], [clone]); assert code != 0, out  # no grant: it cannot run
    code, out = sbx([str(py), "-I", "-c", "import sys; print(sys.version_info[:2])"], [clone, mpy]); assert code == 0, out
    # no managed match: the error says so, names the folder and the owner's step; nothing is downloaded
    rec = Rec(); why, clone, log = go("pmx", rec)
    assert why.startswith("exit") and "no Python 3.99 in uv's managed folder " + str(mpy) in why and "uv python install 3.99" in why, why
    assert "No interpreter found for Python 3.99" in log and not list(mpy.glob("*3.99*")), log
    # no managed folder saved: as before (system only), and the error says none was found
    rec = Rec(); why, clone, log = go("pm", rec, "pm-none", pydir="")
    assert why.startswith("exit") and "(none found)" in why and "uv python install " + ver in why, why
    assert all(str(mpy) not in r for _, _, r, _ in rec.calls)
    # the preflight (factory-setup) agrees
    assert "uv python install 3.99" in pr.python_missing("3.99", sb, pydir)
    assert pr.python_missing(ver + "\n", sb, pydir) == "", pr.python_missing(ver, sb, pydir)
finally:
    shutil.rmtree(mpy, ignore_errors=True)
PY
  ok "managed Python: a pin the system lacks is found in the owner's uv folder (saved once by the area's setup; read in steps 1 and 2, the venv's python links into it); broad, closed or odd folders are refused; the folder is read-only inside steps 1 and 2 (a write is EPERM); a session inside the wall can run .venv/bin/python only with the folder readable; no match: the error names the version and uv python install; no saved folder: as before; no download ever; the factory-setup preflight agrees" $?
  # ---- uv inside the wall: a real area layout (the clone under .factory/work/<id>, the area root hidden as the wall hides it).
  # Without the stop file a session's area has (work/pyproject.toml) uv stops on the hidden area's pyproject.toml. With it (and
  # the stop file) `uv run --frozen --no-sync pytest|ruff|ty` and `.venv/bin/python -m pytest`
  # work in a workspace whose tests import a member, given a pytest config and a ruff config at the repo's root.
  # Needs PyPI (it locks pytest, ruff, ty), so it runs where the hatchling workspace above could be locked.
  if [ "$WS" = 1 ]; then
  PR="$H/lockgen/pilot"; mkdir -p "$PR/packages/a/src/a" "$PR/packages/b/src/b" "$PR/tests"
  printf '[project]\nname = "pilot"\nversion = "0.1.0"\nrequires-python = ">=3.9"\ndependencies = ["a", "b"]\n[dependency-groups]\nbuild = ["hatchling==1.27.0", "editables==0.5"]\ndev = ["pytest", "ruff", "ty"]\n[tool.uv]\ndefault-groups = ["build", "dev"]\n[tool.uv.sources]\na = { workspace = true }\nb = { workspace = true }\n[tool.uv.workspace]\nmembers = ["packages/*"]\n[build-system]\nrequires = ["hatchling==1.27.0"]\nbuild-backend = "hatchling.build"\n[tool.hatch.build.targets.wheel]\nbypass-selection = true\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n' > "$PR/pyproject.toml"
  printf 'line-length = 100\n' > "$PR/ruff.toml"; printf '[environment]\npython-version = "3.9"\n' > "$PR/ty.toml"
  for m in a b; do
    printf '[project]\nname = "%s"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n[build-system]\nrequires = ["hatchling==1.27.0"]\nbuild-backend = "hatchling.build"\n' "$m" > "$PR/packages/$m/pyproject.toml"
    echo "NAME = '$m'" > "$PR/packages/$m/src/$m/__init__.py"
  done
  printf 'import a\nimport b\n\n\ndef test_members():\n    assert (a.NAME, b.NAME) == ("a", "b")\n' > "$PR/tests/test_members.py"
  SO="$H/lockgen/solo"; mkdir -p "$SO/src/solo" "$SO/tests"  # one project, not a workspace root: uv looks above it
  printf '[project]\nname = "solo"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n[dependency-groups]\nbuild = ["hatchling==1.27.0", "editables==0.5"]\ndev = ["pytest", "ruff", "ty"]\n[tool.uv]\ndefault-groups = ["build", "dev"]\n[build-system]\nrequires = ["hatchling==1.27.0"]\nbuild-backend = "hatchling.build"\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n' > "$SO/pyproject.toml"
  cp "$PR/ruff.toml" "$PR/ty.toml" "$SO/"; echo "NAME = 'solo'" > "$SO/src/solo/__init__.py"
  printf 'import solo\n\n\ndef test_solo():\n    assert solo.NAME == "solo"\n' > "$SO/tests/test_solo.py"
  (cd "$PR" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock -q && git init -q && cd "$SO" && UV_CACHE_DIR="$H/lockcache" tmo 240 "$UVR" lock -q && git init -q) 2>/dev/null || WS2=0
  if [ "${WS2:-1}" = 0 ]; then echo "note: cannot lock the pilot-like workspace: the in-wall uv checks are not run"; [ "${CI:-}" != true ] || ok "CI: the pilot-like workspace locks" 1; else
  say "real uv: in the wall"
  PATH="$(dirname "$UVR"):$PATH" python3 -I - "$ROOT" "$RA" "$H" "$UVR" <<'PY'
import faulthandler, sys, time
faulthandler.dump_traceback_later(420, exit=True)  # a hang: every thread's stack on stderr, then exit (the test FAILs)
def say(m): print(time.strftime("%H:%M:%S"), "test_lib_prepare_uv:", m, file=sys.stderr, flush=True)
def tail(path, n=40):
    try: return "\n".join(open(path, errors="replace").read().splitlines()[-n:])
    except OSError: return "(no log)"
import importlib.util, shutil, sys, tempfile
from pathlib import Path
root, ra, h, uvr = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
def load(n, p):
    s = importlib.util.spec_from_file_location(n, root + "/" + p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
sb, pr, wl = load("sandbox", "lib/sandbox.py"), load("prepare", "lib/prepare.py"), load("wall", "lib/wall.py")
_inst = pr.install
def _timed(*a, **k):
    t0 = time.time()
    try:
        return _inst(*a, **k)
    finally:
        say(f"  {Path(str(k.get('log'))).name}: prepare took {time.time() - t0:.1f}s")
pr.install = _timed
import subprocess
# a real area outside this checkout (its own git repo, whose root pyproject.toml claims the clones), as the wall hides it
cache = pr.cache_dir(ra / ".factory")  # the earlier parts' area cache: the same wheels are not downloaded again
ra = Path(tempfile.mkdtemp(prefix="factory-wallarea.", dir="/private/tmp")).resolve()
subprocess.run(["git", "init", "-q"], cwd=ra, check=True, timeout=60)
(ra / "pyproject.toml").write_text('[project]\nname = "owner"\nversion = "0"\n[tool.uv.workspace]\nmembers = [".factory/work/*"]\n')
site = ra / ".factory"; work = site / "work"; stop = work / "pyproject.toml"
(work).mkdir(parents=True); (site / "shell").mkdir()
def prepared(name):
    clone = work / name; shutil.copytree(h / "lockgen" / name, clone)
    st = Path(tempfile.mkdtemp(prefix="factory-prepare-", dir=pr.staging_root())).resolve(); shutil.copytree(clone, st / "src")
    try:
        why = pr.install(("uv", "sync", "--frozen"), clone, st / "src", sandbox=sb, shell=site / "shell", cache=cache,
                         tmp=h / "rtmp", log=h / f"{name}.log", hidden=[Path.home(), h / "fh", ra], timeout=240)
    finally:
        shutil.rmtree(st)
    assert why == "", (why, tail(h / f"{name}.log"))
    return clone
say("pilot: prepare a workspace with pytest, ruff, ty"); pilot = prepared("pilot")
say("solo: prepare a single project"); solo = prepared("solo")
tmp = site / "shell" / "tmp"; tmp.mkdir(parents=True)  # the sessions' TMPDIR
senv = {k: v for k, v in wl.wall_settings(site, h / "fh")["env"].items() if k.startswith(("UV_", "TMPDIR"))}
assert senv.get("UV_CACHE_DIR", "").startswith(str(tmp) + "/"), senv  # sessions' uv cache: in their own TMPDIR, never ~/.cache/uv
def wall_run(clone, cmd):  # as a session's shell: the real HOME (hidden, as in a session) and the area root hidden, writes only in
    # work/ and shell/tmp, no network; uv's env is exactly what the area's settings give a session (the pilot's -r3 run: uv opened
    # ~/.cache/uv and stopped with "Operation not permitted" because the session env named no cache)
    return sb.run(cmd, write=[work, tmp], read=[work, uvr], hidden=[ra, Path.home()], cwd=clone, timeout=120, env={
        "PATH": ":".join([*sb.tool_dirs(), *sb.SYSTEM_PATH]), "HOME": str(Path.home()), **senv})
def cmds(clone):
    return {"uv run pytest": [uvr, "run", "--frozen", "--no-sync", "pytest", "-q"], ".venv python -m pytest": [str(clone / ".venv/bin/python"), "-m", "pytest", "-q"],
            "uv run ruff check": [uvr, "run", "--frozen", "--no-sync", "ruff", "check", "."], "uv run ty check": [uvr, "run", "--frozen", "--no-sync", "ty", "check"]}
def results(clone):
    return {k: wall_run(clone, c) for k, c in cmds(clone).items()}
try:
    stop.unlink(missing_ok=True)  # the area root is hidden and nothing above the clone stops uv
    say("without the stop file"); r = results(solo)  # a single project without the stop file: uv reads the hidden area's pyproject.toml
    assert r["uv run pytest"][0] not in (0, None) and b"Operation not permitted" in r["uv run pytest"][1], r["uv run pytest"]  # None: timed out
    assert r["uv run ruff check"][0] not in (0, None) and r["uv run ty check"][0] not in (0, None), r
    stop.write_text(wl.STOP_FILE)  # what a session's area has
    say("with the stop file")
    for clone in (pilot, solo):  # a workspace whose tests import a member, and a single project
        r = results(clone)  # the stop file alone is enough (sessions get no UV_NO_CONFIG: the repo's own [tool.uv] applies)
        for k, (code, out) in r.items():
            assert code == 0, (clone.name, k, out.decode(errors="replace")[-600:])
        assert b"1 passed" in r["uv run pytest"][1] and b"1 passed" in r[".venv python -m pytest"][1], r
    # what the repo must hold: a pytest config and a ruff config at its root (else the tools look above the clone: the hidden area)
    pp = pilot / "pyproject.toml"; text = pp.read_text()
    pp.write_text(text.replace('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', ""))
    code, out = wall_run(pilot, cmds(pilot)[".venv python -m pytest"]); no_pytest = (code, out.decode(errors="replace")[-200:])
    pp.write_text(text); (pilot / "ruff.toml").rename(pilot / "ruff.off")
    code, out = wall_run(pilot, cmds(pilot)["uv run ruff check"]); no_ruff = (code, out.decode(errors="replace")[-200:])
    (pilot / "ruff.off").rename(pilot / "ruff.toml")
    print("without a pytest config:", no_pytest, "| without a ruff config:", no_ruff, file=sys.stderr)
    assert no_pytest[0] not in (0, None) and no_ruff[0] not in (0, None), (no_pytest, no_ruff)
finally:
    shutil.rmtree(tmp, ignore_errors=True); shutil.rmtree(ra, ignore_errors=True)
PY
  ok "in the wall (the area root hidden, the clone under .factory/work/<id>): uv stops on the hidden area's pyproject.toml for a single project without the stop file; with it, uv run --frozen --no-sync pytest, ruff check and ty check and .venv/bin/python -m pytest pass in a workspace whose tests import a member; without a pytest config or a ruff config at the repo's root they fail" $?
  fi
  fi
fi

exit $fail
