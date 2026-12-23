#!/usr/bin/env bash
# lib/sandbox.py, the box commands run in: what a command can read, whom it can signal, what is swept after it.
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

# ---- signals, survivors, reads
python3 -I - "$ROOT" "$H" <<'PY'
import importlib.util, os, subprocess, sys, tempfile, time
from pathlib import Path
root, h = sys.argv[1], Path(sys.argv[2])
s = importlib.util.spec_from_file_location("sandbox", root + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
scratch = Path(tempfile.mkdtemp(prefix="sbx-t-")).resolve(); kw, tmp, shell = scratch / "checkout", scratch / "tmp", scratch / "shell"
for d in (kw, tmp, shell): d.mkdir()
mk = scratch / "run.mark"; sb.MARK = mk; sb.INHERIT = (os.open(mk, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o600),)  # as a session's keeper does
other = Path(tempfile.mkdtemp(prefix="other-t-")).resolve(); (other / "secret.txt").write_text("hunter2\n")
(shell / "mine.txt").write_text("ok\n")
env = {"PATH": sb.path_value(), "HOME": str(shell), "TMPDIR": str(tmp)}
hid = [Path.home(), h]
def go(cmd, swept=None, left=None):
    return sb.run(["/bin/sh", "-c", cmd.replace("TAG", "7" + U)], write=[kw, tmp], read=[shell], hidden=hid, cwd=kw, env=env, timeout=60, work=scratch, swept=swept, left=left)
U = str(os.getpid())  # unique marker: two copies of this test can run at once
def pids(tag): return subprocess.run(["pgrep", "-f", "^" + tag + "$"], capture_output=True, text=True).stdout.split()
def gone(tag, t=20):  # poll (not a fixed sleep) until no process matches: a killed process takes a moment to vanish under load
    end = time.time() + t
    while pids(tag) and time.time() < end: time.sleep(0.05)
# reads: what plain tools need works ...
code, out = go('test -f "$HOME/mine.txt" && grep -q ok "$HOME/mine.txt" && git --version >/dev/null && python3 -c "print(1)" >/dev/null 2>&1 && ls /usr/bin >/dev/null && echo fine > f && cat f && git init -q . && test -d .git && echo gitok')
assert code == 0 and b"gitok" in out, (code, out)
# ... and nothing else is readable: another temp folder, /Volumes, /Users, the installer's HOME, the factory home
for what in (f"cat {other}/secret.txt", "ls /Volumes", "ls /Users", f"ls {Path.home()}", f"cat {Path.home()}/.zshrc", f"ls {h}", f"cat {scratch}/profile.sb", "ls /private/tmp", f"ls {other}"):
    code, out = go(what + " >/dev/null 2>&1")
    assert code != 0, "was readable: " + what
# signals: a command cannot kill a process outside the sandbox (nor stop it)
v = subprocess.Popen(["sleep", "7" + U + "1"])
code, out = go(f"kill -9 {v.pid}; kill -STOP {v.pid}; true")
time.sleep(0.5)
assert v.poll() is None, "a sandboxed command killed a process outside"
v.kill(); v.wait()
# survivors: a double fork + setsid child that keeps its output or its cwd is swept and recorded
sw = []
code, out = go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG2\'])\n    os._exit(0)\n"; echo spawned', sw)
gone("sleep 7" + U + "2")
assert b"spawned" in out and not pids("sleep 7" + U + "2"), "a setsid survivor outlived the command"
assert any("sleep 7" + U + "2" in x for x in sw), sw
sw = []
go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    os.close(1); os.close(2)\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG3\'])\n    os._exit(0)\n"; echo x', sw)
gone("sleep 7" + U + "3")
assert not pids("sleep 7" + U + "3"), "a setsid survivor with a cwd in the checkout outlived the command"
# only what the run started is swept; an older process with its cwd in a folder the sandbox writes is "not ours"
old = subprocess.Popen(["sleep", "7" + U + "5"], cwd=kw)
time.sleep(1.2)                       # ps has whole seconds: the run must start in a later second
sw, lf = [], []
code, out = go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG6\'])\n    os._exit(0)\n"; echo spawned', sw, lf)
gone("sleep 7" + U + "6")
assert b"spawned" in out, out
assert old.poll() is None, "the sweep killed a sleep it did not start"
assert any("sleep 7" + U + "5" in x and "not ours, left alone" in x for x in lf), lf
assert not any("sleep 7" + U + "5" in x for x in sw), sw
assert not pids("sleep 7" + U + "6") and any("sleep 7" + U + "6" in x for x in sw), "a setsid child of the command was not swept: " + repr(sw)
# marker only: a process started during the command that dropped the marker (and was never seen below it)
# is never killed for its cwd alone: the command is refused (the session is stopped) and the process named
(kw / "esc.py").write_text(f"""import os, time
if os.fork() == 0:
    os.setsid(); time.sleep(0.3)
    if os.fork() == 0:
        os.closerange(3, 1024); open("unmarked.pid", "w").write(str(os.getpid()))
        os.execv("/bin/sleep", ["sleep", "7{U}7"])
    os._exit(0)
""")
sw = []
try: go("python3 esc.py; sleep 1.5; echo x", sw)
except RuntimeError as e: assert "without the run's marker" in str(e) and "sleep 7" + U + "7" in str(e), e
else: raise SystemExit("an unmarked process under the checkout did not stop the command")
esc = int((kw / "unmarked.pid").read_text())
assert any("not marked: NOT killed" in x for x in sw), sw
assert pids("sleep 7" + U + "7") == [str(esc)], "the unmarked process was killed (cwd alone must never kill)"
os.kill(esc, 9)  # only the pid it recorded
old.kill(); old.wait()
import shutil; shutil.rmtree(scratch); shutil.rmtree(other)
PY
ok "sandbox: tools work; another temp folder, /Volumes, /Users, HOME and the factory home are unreadable; a command cannot signal outside; setsid survivors holding the marker are killed and recorded; an unmarked one is named, not killed (marker only)" $?

# ---- python3 under HOME is not read-widened
python3 -I - "$ROOT" <<'PY'
import importlib.util, os, shutil, sys, tempfile
from pathlib import Path
root = sys.argv[1]
fh = Path(tempfile.mkdtemp(prefix="fakehome-")).resolve(); (fh / "bin").mkdir()
(fh / "bin" / "python3").write_text("#!/bin/sh\nexit 0\n"); (fh / "bin" / "python3").chmod(0o755)  # a python3 that lives under HOME
os.environ["HOME"] = str(fh); os.environ["PATH"] = f"{fh}/bin:/usr/bin:/bin"
s = importlib.util.spec_from_file_location("sandbox", root + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
assert any(x.startswith("python3 ->") for x in sb.home_tools()), sb.home_tools()
assert not any(str(fh) in ln for ln in sb.profile([], [], []).splitlines() if "allow file-read-data" in ln), "the profile widened reads to a folder under HOME"
shutil.rmtree(fh, ignore_errors=True)
PY
ok "python3 under HOME: named by home_tools, and reads are not widened to it" $?

# ---- the sweep works in any locale; an unreadable process table = RuntimeError
for LOC in de_DE.UTF-8 ja_JP.UTF-8 fr_FR.UTF-8 ""; do
  env -u LC_ALL ${LOC:+LANG=$LOC LC_TIME=$LOC} python3 -I - "$ROOT" <<'PY'
import importlib.util, os, subprocess, sys, tempfile, time
from pathlib import Path
root = sys.argv[1]
s = importlib.util.spec_from_file_location("sandbox", root + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
scratch = Path(tempfile.mkdtemp(prefix="sbx-l-")).resolve(); kw, tmp, shell = scratch / "checkout", scratch / "tmp", scratch / "shell"
for d in (kw, tmp, shell): d.mkdir()
mk = scratch / "run.mark"; sb.MARK = mk; sb.INHERIT = (os.open(mk, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o600),)  # as a session's keeper does
env = {"PATH": sb.path_value(), "HOME": str(shell), "TMPDIR": str(tmp)}
U = str(os.getpid())
def go(cmd, **kw_):
    return sb.run(["/bin/sh", "-c", cmd.replace("TAG", "8" + U)], write=[kw, tmp], read=[shell], hidden=[Path.home()], cwd=kw, env=env, timeout=60, work=scratch, **kw_)
def pids(tag): return subprocess.run(["pgrep", "-f", "^" + tag + "$"], capture_output=True, text=True).stdout.split()
def gone(tag, t=20):  # poll (not a fixed sleep) until no process matches: a killed process takes a moment to vanish under load
    end = time.time() + t
    while pids(tag) and time.time() < end: time.sleep(0.05)
old = subprocess.Popen(["sleep", "8" + U + "5"], cwd=kw)
time.sleep(1.2)
sw, lf = [], []
code, out = go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG6\'])\n    os._exit(0)\n"; echo spawned', swept=sw, left=lf)
gone("sleep 8" + U + "6")
loc = os.environ.get("LANG", "unset")
assert b"spawned" in out and old.poll() is None, (loc, out)
assert any("sleep 8" + U + "5" in x and "not ours" in x for x in lf), (loc, lf)
assert not pids("sleep 8" + U + "6") and any("sleep 8" + U + "6" in x for x in sw), (loc, sw)
# ps output that cannot be parsed: the table is None, the run raises (the session is stopped) and records it
real = sb.subprocess.run
class R:  returncode = 0; stdout = b"garbage line one\nanother garbage line\n"; stderr = b""
sb.subprocess.run = lambda cmd, *a, **k: R() if cmd[0] == "/bin/ps" else real(cmd, *a, **k)
sw = []
try: go("true", swept=sw)
except RuntimeError as e: assert "process table" in str(e), e
else: raise SystemExit("an unreadable process table did not stop the run")
assert "could not read process table" in sw, sw
sb.subprocess.run = real
old.kill(); old.wait()
import shutil; shutil.rmtree(scratch)
PY
  ok "sweep in locale ${LOC:-unset}: setsid child swept, older foreign sleep left alone; unparsable ps = RuntimeError + recorded" $?
done

# ---- lsof
python3 -I - "$ROOT" <<'PY'; ok "lsof exiting non-zero (even with output), printing an unknown line or nothing is never trusted" $?
import importlib.util, os, sys
s = importlib.util.spec_from_file_location("sandbox", sys.argv[1] + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
real = sb.subprocess.run
class R:
    def __init__(self, rc, out): self.returncode, self.stdout, self.stderr = rc, out, b""
good = f"p{os.getpid()}\nf3\nn/tmp/x\n".encode()
for rc, out in ((1, good), (0, good + b"zjunk\n"), (0, b"")):
    sb.subprocess.run = lambda cmd, *a, _r=R(rc, out), **k: _r if cmd[0] == "/usr/sbin/lsof" else real(cmd, *a, **k)
    assert sb._lsof_under(["/tmp/x"]) is None, (rc, out)
    killed, why = sb.leftovers("/tmp/x", [])
    assert killed == [] and "process table" in why, why
sb.subprocess.run = real
PY

# ---- the one file taken out of a session's clone
python3 -I - "$ROOT" "$H" <<'PY'; ok "safe_copy: a link, a folder, a fifo, a file that is no git bundle and one over the limit are refused; a bundle is copied" $?
import importlib.util, os, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("m", sys.argv[1] + "/lib/sandbox.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
d = Path(sys.argv[2]) / "copy"; d.mkdir(); good = d / "good"; good.write_bytes(b"# v2 git bundle\n" + b"x" * 200)
(d / "link").symlink_to(good); (d / "dir").mkdir(); os.mkfifo(d / "fifo")
(d / "gitdir").write_text("gitdir: /private/tmp/x/.git\n"); (d / "v1").write_bytes(b"# v1 git bundle\n" + b"x" * 200)
def refused(name):
    try:
        m.safe_copy(d / name, d / f"out-{name}")
    except RuntimeError:
        return
    raise AssertionError("copied: " + name)
for name in ("link", "dir", "fifo", "gitdir", "v1", "missing"):
    refused(name)
assert m.safe_copy(good, d / "out").read_bytes() == good.read_bytes()
m.BUNDLE_MAX = 100; refused("good")
PY
exit $fail
