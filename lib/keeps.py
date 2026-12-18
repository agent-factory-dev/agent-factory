"""keeps_working (moved from bin/site-run, item 24b) and the no-working-tree merge into main. Standard library only.

Both take the caller's modules and helpers (site-run's sandbox and wall, its trusted-repo git), so a test that
patches site-run's sandbox (tests/test_11_governance.sh) patches what runs here.
"""

import re
import shutil
import tempfile
from pathlib import Path


def failure(repo, shell, ref, commands, *, sandbox, wall, env_of, hidden, timeout=300, swept=None, left=None, on_start=None):
    """Run each keeps_working command in a fresh checkout of `ref` (from the trusted repo) made and used
    only inside sandbox-exec (never unsandboxed: RuntimeError if there is none); return the SEND BACK
    text for the first failure, else ''. env_of(shell, tmp): the sandboxed git env; hidden(site_dir): folders hidden."""
    if not commands:
        return ""
    bad = sandbox.home_tools()
    if bad:
        raise RuntimeError(f"{sandbox.HOME_TOOL_MSG} ({'; '.join(bad)})")
    scratch = Path(tempfile.mkdtemp(prefix="keeps-")).resolve()
    try:
        kw, tmp = scratch / "checkout", scratch / "tmp"
        kw.mkdir()
        tmp.mkdir()
        genv, hide = env_of(shell, tmp), hidden(Path(shell).parent)
        for step, read in ((["init", "-q", "."], ()), (["fetch", "-q", "--no-tags", str(repo), ref], (repo,)),
                           (["checkout", "-q", "FETCH_HEAD"], ())):  # fmt: skip
            code, out = sandbox.run(
                [sandbox.git_binary(), *wall.GIT_SAFE, *step], write=[kw], read=[shell, *read], hidden=hide,
                cwd=kw, env=genv, timeout=timeout, work=scratch, swept=swept, left=left,
            )  # fmt: skip
            if code != 0:
                why = "timed out" if code is None else out.decode("utf-8", "replace").strip()[-300:]
                raise RuntimeError(f"cannot check out {ref} for keeps_working: {why}")
        env = {"PATH": sandbox.path_value(), "HOME": str(shell), "TMPDIR": str(tmp)}
        for cmd in commands:
            code, out = sandbox.run(
                ["/bin/sh", "-c", cmd], write=[kw, tmp], read=[shell], hidden=hide, cwd=kw, env=env, timeout=timeout,
                work=scratch, swept=swept, left=left, on_start=on_start,
            )  # fmt: skip
            if code != 0:
                why = f"timed out after {timeout} seconds" if code is None else f"exit {code}"
                tail = "\n".join(out.decode("utf-8", "replace").splitlines()[-20:])
                return f"SEND BACK\n\nkeeps_working failed: `{cmd}` ({why}). Last 20 lines of output:\n{tail}"
        return ""
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def merge_main(git, repo, branch, item_id):
    """Merge refs/factory/<id> into main with no working tree (nothing a builder wrote is ever put on disk
    outside a sandbox): merge-tree makes the merged tree, commit-tree the merge commit (parents: the old
    main, then the checked commit), update-ref moves main only if it is still the old main. Returns ''
    when done, else why not (a conflict, or main moved). git(repo, *args, check=True): site-run's trusted-repo git."""

    def out(*args):
        return git(repo, *args).stdout.decode("utf-8", "replace").strip()

    ref = f"refs/factory/{item_id}"
    old = out("rev-parse", "--verify", "refs/heads/main^{commit}")
    tip = out("rev-parse", "--verify", f"{ref}^{{commit}}")
    mt = git(repo, "merge-tree", "--write-tree", "--no-messages", old, tip, check=False)
    lines = mt.stdout.decode("utf-8", "replace").split("\n")
    if mt.returncode != 0:
        return "merge conflict: " + (" ".join(lines[1:6]) if mt.returncode == 1 else mt.stderr.decode("utf-8", "replace")).strip()
    tree = lines[0].strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
        return f"merge-tree gave no tree: {mt.stdout[:100]!r}"
    new = out("commit-tree", tree, "-p", old, "-p", tip, "-m", f"Merge {branch}")
    cas = git(repo, "update-ref", "-m", f"merge {branch}", "refs/heads/main", new, old, check=False)
    if cas.returncode != 0:
        return "main moved while merging: " + cas.stderr.decode("utf-8", "replace").strip()
    return ""
