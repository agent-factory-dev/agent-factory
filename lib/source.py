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
    fhome = Path(home).resolve()  # the factory home holds the plugin folder, events and every site
    if real == fhome or fhome in real.parents or real in fhome.parents:
        return [f"source {src} is inside (or contains) the factory home {fhome}"]
    if (p / ".git").is_file():  # a worktree or submodule: its objects live in another folder the wall never denies
        return [f"source {src} is a git worktree (its .git is a file): use the main clone"]
    r = git(wall, site_dir, p, "rev-parse", "--absolute-git-dir")
    if r.returncode != 0:
        return [f"source {src} is not a git repository: {text(r)}"]
    gdir = Path(r.stdout.decode("utf-8", "replace").strip())
    if (gdir / "objects" / "info" / "alternates").exists() or (gdir / "objects" / "info" / "http-alternates").exists():
        return [f"source {src} borrows objects from another repo (alternates): its object store is outside the denied path"]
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
    """Fetch the source's main into the trusted repo and fast-forward main to it, never otherwise. The trusted
    main is never merged into locally, so it only ever lags the source; a rewritten source main (no fast-forward)
    is the one failure. Returns '' (moved, or nothing new) else why not."""
    r = git(wall, site_dir, repo, "-c", "core.alternateRefsCommand=", "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--no-prune",
            "--no-recurse-submodules", str(src), "+refs/heads/main:refs/factory-source/main")  # fmt: skip
    if r.returncode != 0:
        return "cannot fetch the source: " + text(r)
    new = (
        git(
            wall,
            site_dir,
            repo,
            "rev-parse",
            "--verify",
            "refs/factory-source/main^{commit}",
        )
        .stdout.decode()
        .strip()
    )
    old = git(wall, site_dir, repo, "rev-parse", "--verify", "refs/heads/main^{commit}").stdout.decode().strip()
    if len(new) < 40 or len(old) < 40:
        return "cannot read main in the trusted repo or the source"
    if new == old:
        return ""
    if git(wall, site_dir, repo, "merge-base", "--is-ancestor", old, new).returncode != 0:
        return f"the source's main ({new[:10]}) is not a fast-forward of the site's main ({old[:10]}): was the source's history rewritten?"
    r = git(
        wall,
        site_dir,
        repo,
        "update-ref",
        "-m",
        "refresh from source",
        "refs/heads/main",
        new,
        old,
    )
    return "" if r.returncode == 0 else "main moved while refreshing: " + text(r)


def exported(wall, site_dir, src, item, tip):
    """True if the source's branch factory/<item> is already at tip (an export that finished before a kill)."""
    r = git(wall, site_dir, Path(src), "rev-parse", "--verify", "-q", f"refs/heads/factory/{item}^{{commit}}")
    return bool(src) and r.returncode == 0 and r.stdout.decode().strip() == tip


def export(wall, site_dir, repo, src, item, tip):
    """Fetch the checked commit `tip` from the trusted repo into the source as refs/heads/factory/<item>. Only a
    fetch run in the source with the safe options: no `+` in the refspec, so an existing branch that is not an
    ancestor of tip is refused by git. Never main, never a push, never the working tree (git refuses a
    checked-out branch). Returns '' or why not."""
    ref = f"refs/heads/factory/{item}"
    if git(wall, site_dir, repo, "check-ref-format", ref).returncode != 0:
        return f"{item!r} cannot be a branch name"
    p = Path(src)
    url = git(wall, site_dir, p, "ls-remote", "--get-url", str(repo)).stdout.decode().strip()
    if url != str(repo):
        return "the source's git config rewrites the trusted repo's address; refusing"
    r = git(wall, site_dir, p, "-c", "core.alternateRefsCommand=", "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--no-prune",
            "--no-recurse-submodules", str(repo), f"{tip}:{ref}")  # fmt: skip
    if r.returncode != 0:
        return f"git refused to put {tip[:10]} at factory/{item} in the source (an existing branch that is not an ancestor, or a checked-out one?): {text(r)}"
    got = git(wall, site_dir, p, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.decode().strip()
    return "" if got == tip else f"factory/{item} in the source is at {got[:10]}, not {tip[:10]}"
