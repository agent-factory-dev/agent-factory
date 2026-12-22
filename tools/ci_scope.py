#!/usr/bin/env python3
"""The decisions the CI workflows make, as code that tests/test_ci_scope.sh can check. What runs when: docs/ci.md.

usage:
  tools/ci_scope.py scope BASE HEAD   print `full` (run the Mac shards) when a file changed since the merge base of BASE and HEAD is
                                      on the Mac list or cannot be placed, or a test's class went from
                                      `linux` to `mac`, else `linux`. An empty diff or a git error is `full`.
  tools/ci_scope.py tests CLASS       print the test files of a class of tests/classes.txt (`linux` or `mac`). Exit 1 when a test
                                      file has no class, or a line of the list is wrong.
  tools/ci_scope.py skips LOGDIR      exit 1 when a run-all log has a SKIP line and its test is not Mac-only, or there are no logs.
  tools/ci_scope.py gate LINT LINUX SCOPE SHARDS VALUE
                                      exit 0 when the required `tests` check may be green. The first four are job results,
                                      VALUE is what `scope` printed.
  tools/ci_scope.py report DIR SHARDS URL
                                      after a failed nightly run: open an issue that names the failing tests, or comment on the one
                                      already open. DIR holds each shard's output as shard-<n>.txt, URL is the run's page.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

CLASSES = "tests/classes.txt"
TEST = re.compile(r"tests/(test_[^/]*\.(?:sh|py))")
# A change to one of these waits for the Mac shards: the sandbox, the code that starts sessions, launchd, and what decides or runs CI.
# Every Mac-only test of tests/classes.txt counts too.
MAC_FOLDERS = (".github/workflows/", "templates/launchd/")
MAC_FILES = {
    "bin/factory-prepare",
    "bin/site-check-wall",
    "bin/site-run",
    "lib/egress.py",
    "lib/keeps.py",
    "lib/prepare.py",
    "lib/sandbox.py",
    "lib/starter.py",
    "lib/wall.py",
    "tests/run-all.sh",
    "tools/ci_scope.py",
    # the v1 session runner
    "agents/v1/builder.md",
    "lib/v1/control/contracts.py",
    "lib/v1/control/service.py",  # installs the launchd job
    "lib/v1/delivery/models.py",
    "lib/v1/delivery/runner.py",
    "lib/v1/delivery/session.py",
    "lib/v1/delivery/stages/build.py",
    # parts of Mac-only tests: no Linux test uses them
    "tests/deny_build.py",
    "tests/drop_kill.py",
    "tests/fixtures/item-clear.md",
    "tests/fixtures/item-vague.md",
    "tests/make-stub-claude.sh",
    "tests/run_kill.py",
    "tests/stage_build.py",
    "tests/stub_claude.py",
    "tests/sweep-test-areas.sh",
    "tests/v1/stub_session.py",
    "tests/v1/test_build.py",
    "tests/verify.sh",
    "tests/wall_timeout.py",
}
# Everything else that has a known place is tested on Linux before a merge, and on a Mac by the nightly run.
FOLDERS = (
    ".claude-plugin/",
    "agents/",
    "bin/",
    "bot/",
    "config/",
    "core/",
    "docs/",
    "finish/",
    "lib/",
    "skills/",
    "templates/",
    "tests/",
    "tools/",
)
ROOT_FILES = {".gitignore", "CHANGELOG.md", "CLAUDE.md", "LICENSE", "README.md", "pyproject.toml", "uv.lock"}
ISSUE_TITLE = "Nightly Mac tests fail on main"


def parse(text):
    """({test file name: `linux` or `mac`}, problems) from the text of tests/classes.txt."""
    found, bad = {}, []
    for n, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split()
        if not words:
            continue
        if len(words) != 2 or words[0] not in ("linux", "mac") or words[1] in found:
            bad.append(f"{CLASSES}:{n}: not `linux <test file>` or `mac <test file>`, or listed twice: {line}")
        else:
            found[words[1]] = words[0]
    return found, bad


def classes(root="."):
    """The class list under root, with a problem for each test file it does not list."""
    found, bad = parse((Path(root) / CLASSES).read_text())
    for f in sorted((Path(root) / "tests").iterdir()):
        if TEST.fullmatch(f"tests/{f.name}") and f.name not in found:
            bad.append(
                f"tests/{f.name} has no class: run it on Linux, then add `linux {f.name}` (passes, no SKIP) or `mac {f.name}` to {CLASSES}"
            )
    return found, bad


def scope(paths, known):
    """`linux` or `full` for a list of changed paths; known: the classes of the test files."""

    def on_linux(p):
        if p in MAC_FILES or p.startswith(MAC_FOLDERS):
            return False
        if test := TEST.fullmatch(p):
            return known.get(test[1]) == "linux"
        return p in ROOT_FILES or p.startswith(FOLDERS)

    return "linux" if paths and all(map(on_linux, paths)) else "full"


def left_linux(base, head, known):
    """Tests that were `linux` at the merge base and are `mac` now: the Linux job stops running them, so a Mac has to."""
    git = ["git", "merge-base", base, head]
    start = subprocess.run(git, check=False, capture_output=True, text=True).stdout.strip()
    old = subprocess.run(["git", "show", f"{start}:{CLASSES}"], check=False, capture_output=True, text=True).stdout
    return [n for n, c in parse(old)[0].items() if c == "linux" and known.get(n) == "mac"]


def changed(base, head):
    """Paths changed between the merge base and head; [] when git cannot say. --no-renames: a move shows its old path too."""
    cmd = ["git", "diff", "--no-renames", "--name-only", "-z", f"{base}...{head}", "--"]
    r = subprocess.run(cmd, check=False, capture_output=True)
    if r.returncode:
        print(r.stderr.decode(errors="replace"), file=sys.stderr)
        return []
    return [p.decode(errors="replace") for p in r.stdout.split(b"\0") if p]


def bad_skips(logdir, known):
    """Problems in a run-all log folder: no logs at all, or a SKIP from a test that is not Mac-only."""
    logs = sorted(Path(logdir).glob("*.log"))
    if not logs:
        return [f"no test logs in {logdir}"]
    bad = []
    for log in logs:
        skips = [s for s in log.read_text(errors="replace").splitlines() if s.startswith("SKIP")]
        if skips and known.get(log.stem) != "mac":
            bad.append(f"{log.stem}: {skips[0]}")
    return bad


def gate(lint, linux, scope_job, shards, value):
    """True when the required check may be green."""
    if (lint, linux, scope_job) != ("success",) * 3:
        return False
    return shards == "success" or (shards == "skipped" and value == "linux")


def failures(folder, shards):
    """One line per failing test, and per shard that ended without a summary, from the shards' output files."""
    lines = []
    for n in range(1, shards + 1):
        f = Path(folder) / f"shard-{n}.txt"
        text = f.read_text(errors="replace") if f.exists() else ""
        # each test's own FAIL line, and the summary's: a shard that was stopped has only the first
        names = dict.fromkeys(re.findall(r"^FAIL(?:ED:)? +(test_[^\s:]+)", text, re.MULTILINE))
        lines += [f"- `{name}` (shard {n})" for name in names]
        if not re.search(r"^tests \d+  failed \d+", text, re.MULTILINE):
            lines.append(f"- shard {n} of {shards} did not finish: some of its tests may not have run")
    return lines


def report(folder, shards, url):
    """Open the nightly issue, or comment on the one that is open. gh takes the repository and the token from its environment."""
    lines = failures(folder, shards) or ["- no test is named in the output: see the run"]
    body = "\n".join([f"The nightly Mac run on `main` failed: {url}", "", *lines, "", "What the nightly run is for: `docs/ci.md`."])
    # The issues list, not a search: a search can miss an issue opened a moment ago. Only the workflow's own issue counts.
    query = "repos/{owner}/{repo}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100"
    found = json.loads(subprocess.run(["gh", "api", query], check=True, capture_output=True, text=True).stdout)
    number = next((str(i["number"]) for i in found if i["title"] == ISSUE_TITLE), None)
    cmd = ["gh", "issue", "comment", number] if number else ["gh", "issue", "create", "--title", ISSUE_TITLE]
    subprocess.run([*cmd, "--body", body], check=True)


def main(argv):
    match argv:
        case ["scope", base, head]:
            paths = changed(base, head)
            print("\n".join(paths) or "no changed files", file=sys.stderr)
            known = classes()[0]
            print("full" if left_linux(base, head, known) else scope(paths, known))
            return 0
        case ["tests", ("linux" | "mac") as wanted]:
            known, bad = classes()
            for b in bad:
                print(b, file=sys.stderr)
            print("\n".join(n for n, c in known.items() if c == wanted))
            return 1 if bad else 0
        case ["skips", logdir]:
            bad = bad_skips(logdir, classes()[0])
            for b in bad:
                print(f"SKIP not allowed on Linux: {b}")
            return 1 if bad else 0
        case ["gate", lint, linux, scope_job, shards, value]:
            good = gate(lint, linux, scope_job, shards, value)
            print(f"lint {lint}, linux {linux}, scope {scope_job} ({value or 'empty'}), shards {shards}: {'green' if good else 'red'}")
            return 0 if good else 1
        case ["report", folder, shards, url]:
            report(folder, int(shards), url)
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
