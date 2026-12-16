"""Run a command under macOS sandbox-exec: the only way the factory touches code a builder could
have written (a work clone, a checkout of its commits). Loaded by path from bin/site-run
(standard library only). Never falls back to running unsandboxed: no sandbox = RuntimeError.

The profile starts from allow-default (a full deny-default profile breaks git's xcrun shim) and
then takes away what matters:
  network*                no network
  mach-lookup, appleevent-send, lsopen
                          nothing can ask the system to act for it (open, osascript, launchctl,
                          Apple events). No mach service had to be allowed: sh, git, python3,
                          test, grep, ls, cat, sleep, seq all run with none.
  process-exec of launchers
                          open, osascript, launchctl and friends cannot even start (belt and
                          braces: osascript -e 1 runs in-process, so only this stops it)
  file-write*             nothing but the folders given (and /dev/null)
  file-read-data of the installer's HOME and the factory home (contents and listings; a path
                          can still be stat-ed, which git needs on the way to a repo)
                          except the folders given and the parents of those (listable so getcwd works:
                          a command can see the names of sibling sites, never what is in them)
"""

import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
LAUNCHERS = (
    "/usr/bin/open", "/usr/bin/osascript", "/bin/launchctl", "/usr/bin/launchctl",
    "/usr/bin/automator", "/usr/bin/shortcuts", "/usr/bin/say", "/usr/bin/osacompile",
    "/usr/bin/sudo", "/usr/bin/su", "/usr/bin/security", "/usr/bin/defaults", "/usr/bin/pbcopy",
    "/usr/bin/pbpaste", "/usr/bin/screencapture", "/usr/bin/afplay", "/usr/sbin/screencapture",
)  # fmt: skip
SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]


def _q(p):
    return '"' + str(Path(p).resolve()).replace("\\", "\\\\").replace('"', '\\"') + '"'


def tool_dirs():
    """Folders of python3 (and what it resolves to), so a command can run it."""
    py = shutil.which("python3")
    return sorted({str(Path(py).parent), str(Path(py).resolve().parent)}) if py else []


def git_binary():
    """The real git. /usr/bin/git is a shim that asks xcrun (which needs mach services and a cache
    file the sandbox rightly refuses), so name the binary it would run. Runs outside the sandbox,
    the system's own tool, and only ever names a path."""
    found = shutil.which("git", path=":".join(SYSTEM_PATH + tool_dirs())) or "/usr/bin/git"
    if found == "/usr/bin/git":
        try:
            r = subprocess.run(["/usr/bin/xcrun", "-f", "git"], capture_output=True, text=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return found
        real = r.stdout.strip()
        if r.returncode == 0 and real.startswith("/") and os.access(real, os.X_OK):
            return real
    return found


def path_value():
    return ":".join([*SYSTEM_PATH, *tool_dirs()])


def profile(write, read, hidden):
    """SBPL text. write/read: folders a command may write / read; hidden: folders it may not read
    (read wins for the folders listed in it)."""
    subs = lambda ps: " ".join(f"(subpath {_q(p)})" for p in ps)
    # getcwd() (git needs it) walks up and lists each parent, so the parents of what may be read are
    # listable (the folder itself only, not what is in its other children): names, never contents
    parents = {str(a) for x in [*read, *write] for a in Path(x).resolve().parents if str(a) != "/"}
    lits = " ".join(f"(literal {_q(p)})" for p in LAUNCHERS)
    return "\n".join([
        "(version 1)", "(allow default)",
        "(deny network*)", "(deny mach-lookup)", "(deny appleevent-send)", "(deny lsopen)",
        f"(deny process-exec {lits})",
        "(deny file-write*)", f'(allow file-write* {subs(write)} (literal "/dev/null"))',
        f"(deny file-read-data {subs(hidden)})", f"(allow file-read-data {subs([*read, *write, *tool_dirs()])})",
        "(allow file-read-data " + " ".join(f"(literal {_q(p)})" for p in sorted(parents)) + ")", "",
    ])  # fmt: skip


def run(cmd, *, write, read, hidden, cwd, env, timeout=300, work=None):
    """Run cmd (a list) in the sandbox with exactly env. Returns (exit code or None if it timed out,
    the last 64 KB of stdout+stderr as bytes). Everything it started is killed when it ends.
    RuntimeError if the sandbox cannot start (never runs bare)."""
    own = work is None
    work = Path(tempfile.mkdtemp(prefix="sbx-")) if own else Path(work)
    try:
        prof = work / "profile.sb"
        prof.write_text(profile(write, read, hidden), encoding="utf-8")
        try:
            probe = subprocess.run([SANDBOX_EXEC, "-f", str(prof), "/usr/bin/true"],
                                   capture_output=True, timeout=30, check=False)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RuntimeError(f"cannot sandbox ({e}); not run unsandboxed") from e
        if probe.returncode != 0:
            raise RuntimeError(
                "cannot sandbox: " + probe.stderr.decode("utf-8", "replace").strip()[:200] + "; not run unsandboxed"
            )
        with tempfile.TemporaryFile() as out:
            try:
                p = subprocess.Popen(
                    [SANDBOX_EXEC, "-f", str(prof), "/usr/bin/env", "-i", *(f"{k}={v}" for k, v in env.items()), *cmd],
                    cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                    start_new_session=True,
                )  # fmt: skip
            except OSError as e:
                raise RuntimeError(f"cannot start the sandbox: {e}") from e
            try:
                code = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                code = None
            finally:  # nothing the command started may outlive it
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                p.wait()
            size = out.seek(0, os.SEEK_END)
            out.seek(max(0, size - 65536))
            return code, out.read()
    finally:
        if own:
            shutil.rmtree(work, ignore_errors=True)
