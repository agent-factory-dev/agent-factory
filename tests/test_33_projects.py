#!/usr/bin/env python3
"""D06: factory-project against a temp git repo with a three-deliverable project. No Claude, no network."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = str(ROOT / "bin" / "factory-project")
failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        failures.append(name)


tmp = Path(tempfile.mkdtemp(prefix="factory-test-"))
home = tmp / "home"
ENV = dict(os.environ, AGENT_FACTORY_HOME=str(home), GIT_CONFIG_GLOBAL=str(tmp / "gitconfig"), GIT_CONFIG_SYSTEM="/dev/null")


def fp(*args):
    return subprocess.run([BIN, *args], check=False, env=ENV, capture_output=True, text=True)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, env=ENV, capture_output=True, text=True).stdout


def deliverable(did, title, needs="[]", touches="[x]", status="open", body="- [ ] a box\n\n## Proof\n\n"):
    return (
        f"---\nid: {did}\ntitle: {title}\nstatus: {status}\nclaimed-by: none\nclaimed-at: none\nexpires: none\n"
        f"held-reason: none\nneeds: {needs}\ntouches: {touches}\nbranch: b\n---\n\n# {did}\n\n## Done when\n{body}"
        "## Log\n"
    )


def make_repo(name, files):
    repo = tmp / name
    folder = repo / "proj"
    folder.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    (folder / "project.md").write_text("---\nproject: demo\n---\n# demo\n")
    for fname, text in files.items():
        (folder / fname).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo, folder


try:
    repo, folder = make_repo(
        "r1",
        {
            "D01-a.md": deliverable("D01", "first", touches="[lib/a]"),
            "D02-b.md": deliverable("D02", "second", needs="[D01]", touches="[lib/b]"),
            "D03-c.md": deliverable("D03", "third", touches="[lib/a/sub]"),
        },
    )
    f = str(folder)
    r = fp("next", f)
    check("next lists the ready ones (D02 waits on D01)", "D01" in r.stdout and "D03" in r.stdout and "D02" not in r.stdout, r.stdout)
    n0 = len(git(repo, "log", "--oneline").splitlines())
    r = fp("take", f, "D01", "alice")
    check("take works", r.returncode == 0, r.stderr)
    r = fp("take", f, "D01", "bob")
    check("second take by another name is refused", r.returncode != 0 and "claimed by alice" in r.stderr, r.stderr)
    r = fp("next", f)
    check("D03 not ready: touches overlap a live claim", "D03" not in r.stdout, r.stdout)
    r = fp("take", f, "D03", "bob")
    check("take of an overlapping deliverable is refused", r.returncode != 0 and "touches the same files" in r.stderr, r.stderr)
    check(
        "each change is exactly one commit touching one file",
        len(git(repo, "log", "--oneline").splitlines()) == n0 + 1
        and git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["proj/D01-a.md"],
    )
    ev = home / "events"
    lines = [json.loads(x) for p in ev.glob("*.jsonl") for x in p.read_text().splitlines()] if ev.exists() else []
    check(
        "one factory event per change", len(lines) == 1 and lines[0]["item"] == "demo-D01" and lines[0]["stage"] == "building", str(lines)
    )

    r = fp("done", f, "D01", "alice")
    check("done is refused with an unticked box", r.returncode != 0 and "unticked" in r.stderr, r.stderr)
    p = folder / "D01-a.md"
    p.write_text(p.read_text().replace("- [ ]", "- [x]"))
    r = fp("done", f, "D01", "alice")
    check("done is refused with empty Proof", r.returncode != 0 and "Proof is empty" in r.stderr, r.stderr)
    p.write_text(p.read_text().replace("## Proof\n", "## Proof\ncmd -> ok\n"))
    git(repo, "commit", "-q", "-am", "proof")
    r = fp("done", f, "D01", "alice")
    check("done works with box ticked and Proof written", r.returncode == 0 and "status: done" in p.read_text(), r.stderr)
    check("D02 is ready after D01 is done", "D02" in fp("next", f).stdout)

    # lapsed lease
    fp("take", f, "D02", "alice")
    p2 = folder / "D02-b.md"
    p2.write_text(
        p2.read_text().replace(next(x for x in p2.read_text().splitlines() if x.startswith("expires:")), "expires: 2020-01-01T00:00Z")
    )
    git(repo, "commit", "-q", "-am", "lapse")
    r = fp("take", f, "D02", "bob")
    check(
        "a lapsed lease is taken by another name, the Log says so", r.returncode == 0 and "lease of alice ended" in p2.read_text(), r.stderr
    )

    # hold / owner
    r = fp("hold", f, "D02", "bob", "which one?")
    check("hold works", r.returncode == 0 and "status: held" in p2.read_text(), r.stderr)
    check("held shows no READY", "READY" not in next(x for x in fp("list", f).stdout.splitlines() if x.startswith("D02")))
    r = fp("take", f, "D02", "carol")
    check("take of a held one is refused until owner: is in the Log", r.returncode != 0 and "held" in r.stderr, r.stderr)
    p2.write_text(p2.read_text() + "- 2026-01-01T00:00Z owner: use the first\n")
    git(repo, "commit", "-q", "-am", "answer")
    r = fp("take", f, "D02", "carol")
    check("take works after the owner's answer", r.returncode == 0, r.stderr)
    check(
        "renew and release by the holder",
        fp("renew", f, "D02", "carol").returncode == 0 and fp("release", f, "D02", "carol").returncode == 0,
    )
    check("release by a non-holder is refused", fp("release", f, "D02", "dave").returncode != 0)

    # ten at once
    repo2, folder2 = make_repo("r2", {"D01-a.md": deliverable("D01", "only")})
    procs = [
        subprocess.Popen([BIN, "take", str(folder2), "D01", f"w{i}"], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for i in range(10)
    ]
    codes = [q.wait() for q in procs]
    for q in procs:
        q.stdout.close()
        q.stderr.close()
    check("10 parallel takes: exactly one exits 0", codes.count(0) == 1, str(codes))
    check("10 parallel takes: one commit", len(git(repo2, "log", "--oneline").splitlines()) == 2)

    # check
    r = fp("check", f)
    check("check exits 0 on a good project", r.returncode == 0, r.stdout)
    v1 = ROOT.parent.parent / "design" / "projects" / "v1"
    for label, files, want in (
        ("missing needs id", {"D01-a.md": deliverable("D01", "a", needs="[D09]")}, "D09"),
        ("cycle", {"D01-a.md": deliverable("D01", "a", needs="[D02]"), "D02-b.md": deliverable("D02", "b", needs="[D01]")}, "cycle"),
        ("unknown status", {"D01-a.md": deliverable("D01", "a", status="wip")}, "unknown status"),
        ("no Done when", {"D01-a.md": deliverable("D01", "a").replace("## Done when", "## Whatever")}, "Done when"),
        ("no Proof", {"D01-a.md": deliverable("D01", "a", body="- [ ] x\n")}, "Proof"),
    ):
        _, bad = make_repo("bad-" + label.replace(" ", "-"), files)
        r = fp("check", str(bad))
        check(f"check exits 1: {label}", r.returncode == 1 and want in r.stdout, r.stdout)
    if (v1 / "project.md").is_file():
        r = fp("check", str(v1))
        check("check exits 0 on design/projects/v1", r.returncode == 0, r.stdout)

    # log, tick, proof: under the lock, one file committed
    repo3, folder3 = make_repo("r3", {"D01-a.md": deliverable("D01", "a", body="- [ ] one\n- [ ] two\n\n## Proof\n\n")})
    f3 = str(folder3)
    fp("take", f3, "D01", "me")
    r = fp("tick", f3, "D01", "me", "2")
    t = (folder3 / "D01-a.md").read_text()
    check("tick 2 ticks the second box only", r.returncode == 0 and "- [ ] one" in t and "- [x] two" in t, r.stderr + t)
    check("tick of a box that does not exist is refused", fp("tick", f3, "D01", "me", "3").returncode != 0)
    r = fp("proof", f3, "D01", "me", "cmd -> ok, PR #1")
    t = (folder3 / "D01-a.md").read_text()
    check("proof lands under ## Proof", r.returncode == 0 and "## Proof\n\ncmd -> ok, PR #1" in t, r.stderr + t)
    check("log, tick and proof by someone who does not hold it are refused", fp("log", f3, "D01", "other", "x").returncode != 0)
    import concurrent.futures as cf

    with cf.ThreadPoolExecutor(10) as ex:
        rs = list(ex.map(lambda i: fp("log", f3, "D01", "me", f"line-{i}"), range(10)))
    t = (folder3 / "D01-a.md").read_text()
    check(
        "ten parallel log calls lose no line",
        all(r.returncode == 0 for r in rs) and all(f"log: line-{i}" in t for i in range(10)),
        str([r.stderr for r in rs if r.returncode]),
    )
    check(
        "each change is its own commit of that file only",
        git(repo3, "status", "--porcelain").strip() == ""
        and git(repo3, "log", "--format=%s", "-n", "1").startswith("proj D01: log: line-"),
    )

    # registry
    check("list with nothing registered says so", "no project registered" in fp("list").stdout)
    r = fp("add", f)
    reg = home / "projects.json"
    check(
        "add writes the absolute path, mode 600, nothing else",
        r.returncode == 0
        and json.loads(reg.read_text()) == {"projects": [str(Path(f).resolve())]}
        and stat.S_IMODE(reg.stat().st_mode) == 0o600,
        r.stderr,
    )
    fp("add", str(folder2))
    out = fp("list").stdout
    check("list with no folder lists every registered project", "== " in out and "D01" in out and "D03" in out, out)
    check("add of a folder without project.md is refused", fp("add", str(tmp)).returncode != 0)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if failures else 0)
