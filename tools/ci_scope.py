#!/usr/bin/env python3
"""The decisions .github/workflows/tests.yml makes, as code that tests/test_ci_scope.sh can check.

usage:
  tools/ci_scope.py scope BASE HEAD   print `linux` when every file changed since the merge base of BASE and HEAD is v1 code
                                      that Linux can test, else `full`. Anything unknown, an empty diff or a git error is `full`.
  tools/ci_scope.py skips LOGDIR      exit 1 when a run-all log has a SKIP line and its test is not macOS-only, or there are no logs.
  tools/ci_scope.py gate LINT LINUX SCOPE SHARDS VALUE
                                      exit 0 when the required `tests` check may be green. The first four are job results,
                                      VALUE is what `scope` printed.
"""

import re
import subprocess
import sys
from pathlib import Path

V1_FOLDERS = ("lib/v1/", "tests/v1/", "core/ontology-v1/", "templates/v1/", "docs/v1/", "agents/v1/")
V1_TEST = re.compile(r"tests/test_v1_[^/]*\.sh")
# v1 files whose tests need macOS (sandbox-exec): a change to one runs the full suite.
MACOS_ONLY = {
    "agents/v1/builder.md",
    "lib/v1/contracts.py",
    "lib/v1/models.py",
    "lib/v1/runner.py",
    "lib/v1/session.py",
    "lib/v1/stages/build.py",
    "tests/test_v1_build.sh",
    "tests/v1/test_build.py",
}


def scope(paths):
    """`linux` or `full` for a list of changed paths."""

    def on_linux(p):
        return p not in MACOS_ONLY and (p.startswith(V1_FOLDERS) or V1_TEST.fullmatch(p) is not None)

    return "linux" if paths and all(map(on_linux, paths)) else "full"


def changed(base, head):
    """Paths changed between the merge base and head; [] when git cannot say. --no-renames: a move shows its old path too."""
    cmd = ["git", "diff", "--no-renames", "--name-only", "-z", f"{base}...{head}", "--"]
    r = subprocess.run(cmd, check=False, capture_output=True)
    if r.returncode:
        print(r.stderr.decode(errors="replace"), file=sys.stderr)
        return []
    return [p.decode(errors="replace") for p in r.stdout.split(b"\0") if p]


def bad_skips(logdir):
    """Problems in a run-all log folder: no logs at all, or a SKIP from a test that Linux should have run."""
    logs = sorted(Path(logdir).glob("*.log"))
    if not logs:
        return [f"no test logs in {logdir}"]
    bad = []
    for log in logs:
        skips = [s for s in log.read_text(errors="replace").splitlines() if s.startswith("SKIP")]
        if skips and f"tests/{log.stem}" not in MACOS_ONLY:
            bad.append(f"{log.stem}: {skips[0]}")
    return bad


def gate(lint, linux, scope_job, shards, value):
    """True when the required check may be green."""
    if (lint, linux, scope_job) != ("success",) * 3:
        return False
    return shards == "success" or (shards == "skipped" and value == "linux")


def main(argv):
    match argv:
        case ["scope", base, head]:
            paths = changed(base, head)
            print("\n".join(paths) or "no changed files", file=sys.stderr)
            print(scope(paths))
            return 0
        case ["skips", logdir]:
            bad = bad_skips(logdir)
            for b in bad:
                print(f"SKIP not allowed on Linux: {b}")
            return 1 if bad else 0
        case ["gate", lint, linux, scope_job, shards, value]:
            good = gate(lint, linux, scope_job, shards, value)
            print(f"lint {lint}, linux {linux}, scope {scope_job} ({value or 'empty'}), shards {shards}: {'green' if good else 'red'}")
            return 0 if good else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
