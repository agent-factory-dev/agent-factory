"""A site's SOURCE repo (site.yaml `source:`, an absolute path to the owner's own repo). Loaded by path.

The source is the owner's own work, but its config and hooks are treated as untrusted anyway: every git
command here runs with wall.GIT_SAFE (no hooks, no fsmonitor, ...) and the site's env, never through
a shell, and the factory only ever FETCHES: into the trusted repo (clone, refresh) or into the source
as branch factory/<item> (export). It never pushes, never runs receive-pack in the source, never
writes the source's working tree, index, main or checked-out branch. All git output is bytes.
"""

import subprocess
from pathlib import Path


def git(wall, site_dir, cwd, *args, timeout=300):
    """git in cwd with the safe options and env, as bytes. Never raises: a timeout is 124, no git 127."""
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *wall.GIT_SAFE, *args],
            check=False, capture_output=True, timeout=timeout, env=wall.git_env(site_dir), stdin=subprocess.DEVNULL,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, b"", b"timed out")
    except OSError as e:
        return subprocess.CompletedProcess(args, 127, b"", str(e).encode())


def text(r):
    return (r.stderr or r.stdout).decode("utf-8", "replace").strip()[:300]


def problems(wall, site_dir, src, home):
    """Why `src` cannot be used as a source (a list of sentences; [] = fine)."""
    p = Path(src)
    if not p.is_absolute() or not p.is_dir():
        return [f"source {src} is not an existing folder"]
    real = p.resolve()
    for guard in ((Path(home) / "sites").resolve(), Path(site_dir).resolve()):
        if real == guard or guard in real.parents:
            return [f"source {src} is inside the factory's sites folder"]
    r = git(wall, site_dir, p, "rev-parse", "--git-dir")
    if r.returncode != 0:
        return [f"source {src} is not a git repository: {text(r)}"]
    r = git(wall, site_dir, p, "rev-parse", "--verify", "-q", "refs/heads/main^{commit}")
    if r.returncode != 0:
        return [f"source {src} has no branch main"]
    return []


def clone_bare(wall, site_dir, src, repo):
    """Make the trusted repo from the source's main: a bare clone with no template (so no hooks), no
    remote kept, HEAD on main. Returns '' or why not."""
    r = git(wall, site_dir, site_dir, "clone", "-q", "--bare", "--no-local", "--no-hardlinks", "--template=",
            "--single-branch", "--no-tags", "-b", "main", str(src), str(repo))  # fmt: skip
    if r.returncode != 0:
        return "cannot clone the source: " + text(r)
    for args in (("remote", "remove", "origin"), ("symbolic-ref", "HEAD", "refs/heads/main"),
                 ("rev-parse", "--verify", "refs/heads/main^{commit}")):  # fmt: skip
        r = git(wall, site_dir, repo, *args)
        if r.returncode != 0:
            return f"cannot finish the clone ({args[0]}): " + text(r)
    return ""


def refresh(wall, site_dir, repo, src):
    """Fetch the source's main into the trusted repo and fast-forward main to it, never otherwise.
    Returns '' (moved, or nothing new, or the trusted main is already ahead) else why not (diverged, fetch failed)."""
    r = git(wall, site_dir, repo, "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
            str(src), "+refs/heads/main:refs/factory-source/main")  # fmt: skip
    if r.returncode != 0:
        return "cannot fetch the source: " + text(r)
    new = git(wall, site_dir, repo, "rev-parse", "--verify", "refs/factory-source/main^{commit}").stdout.decode().strip()
    old = git(wall, site_dir, repo, "rev-parse", "--verify", "refs/heads/main^{commit}").stdout.decode().strip()
    if len(new) < 40 or len(old) < 40:
        return "cannot read main in the trusted repo or the source"
    if new == old or git(wall, site_dir, repo, "merge-base", "--is-ancestor", new, old).returncode == 0:
        return ""  # nothing new (or the site's main already has everything the source has)
    if git(wall, site_dir, repo, "merge-base", "--is-ancestor", old, new).returncode != 0:
        return f"the source's main ({new[:10]}) and the site's main ({old[:10]}) have diverged: no fast-forward"
    r = git(wall, site_dir, repo, "update-ref", "-m", "refresh from source", "refs/heads/main", new, old)
    return "" if r.returncode == 0 else "main moved while refreshing: " + text(r)
