#!/usr/bin/env bash
# tools/ci_scope.py: which PRs may skip the macOS shards, which SKIPs are allowed on Linux, and when the required check is green.
set -u
cd "$(dirname "$0")/.."
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)" || exit 1
trap 'rm -rf "${T:?}"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
python3 -I - "$PWD" "$T" <<'PY'
import importlib.util, itertools, subprocess, sys
from pathlib import Path
root, tmp = sys.argv[1], Path(sys.argv[2])
tool = root + "/tools/ci_scope.py"
spec = importlib.util.spec_from_file_location("ci_scope", tool)
c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
fail = 0
def ok(name, good):
    global fail
    print(("ok   " if good else "FAIL ") + name)
    fail |= not good

# ---- scope, on real git diffs
repo = tmp / "repo"; repo.mkdir()
def git(*a): return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()
def write(p, text):
    f = repo / p; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(text)
def commit(): git("add", "-A"); git("commit", "-qm", "x"); return git("rev-parse", "HEAD")
def run(base, head):
    r = subprocess.run([sys.executable, "-I", tool, "scope", base, head], cwd=repo, check=False, capture_output=True, text=True)
    return r.returncode, r.stdout.strip()
git("init", "-qb", "main")
write("lib/old.py", "a = 1\nb = 2\nc = 3\n"); write("lib/v1/a.py", "x\n"); write("lib/v1/session.py", "s\n"); base = commit()
def diff_of(*paths):
    git("checkout", "-qB", "t", base)
    for p in paths: write(p, "new\n")
    return run("main", commit())

V1 = ["lib/v1/a.py", "tests/v1/fakegh/x.py", "tests/test_v1_x.sh", "core/ontology-v1/x.yaml", "templates/v1/x.yaml", "docs/v1/x.md", "agents/v1/checker.md"]
for p in V1: ok(f"linux: {p}", diff_of(p) == (0, "linux"))
ok("linux: every allowed folder at once", diff_of(*V1) == (0, "linux"))
WANT = {"lib/v1/session.py", "tests/v1/test_build.py", "lib/v1/runner.py", "lib/v1/contracts.py", "lib/v1/models.py",
        "lib/v1/stages/build.py", "agents/v1/builder.md", "tests/test_v1_build.sh"}
for p in sorted(WANT): ok(f"full: macOS-only {p}", diff_of("lib/v1/a.py", p) == (0, "full"))
for p in ["bin/factory", "lib/v10/a.py", "lib/v1.py", "tests/test_v1_x.py", "tests/test_v1_x/y.sh", "tests/test_10_ontology.sh",
          "tests/run-all.sh", "tools/ci_scope.py", ".github/workflows/tests.yml", "docs/v1é.md", "new.txt"]:
    ok(f"full: {p} beside a v1 file", diff_of("lib/v1/a.py", p) == (0, "full"))
git("checkout", "-qB", "t", base); git("mv", "lib/old.py", "lib/v1/old.py")
ok("full: a file moved into lib/v1/ shows its old path", run("main", commit()) == (0, "full"))
git("checkout", "-qB", "t", base); git("rm", "-q", "lib/old.py")
ok("full: a deleted old file", run("main", commit()) == (0, "full"))
git("checkout", "-qB", "t", base); write("lib/v1/a.py", "pr\n"); head = commit()
git("checkout", "-q", "main"); write("bin/other", "x\n"); commit()
ok("linux: main moved on; only the PR's own changes count", run("main", head) == (0, "linux"))
ok("full: empty diff", run("main", "main") == (0, "full"))
ok("full: failed diff (unknown commit)", run("no-such-ref", head) == (0, "full"))

# ---- skips
def skips(name, **logs):
    d = tmp / name; d.mkdir()
    for n, text in logs.items(): (d / f"{n}.sh.log").write_text(text)
    return subprocess.run([sys.executable, "-I", tool, "skips", str(d)], check=False, capture_output=True).returncode
ok("skips: none is fine", skips("s1", test_v1_a="ok   a\n") == 0)
ok("skips: a macOS-only test may skip", skips("s2", test_v1_a="ok   a\n", test_v1_build="SKIP: no sandbox-exec\n") == 0)
ok("skips: any other test may not", skips("s3", test_v1_a="SKIP: no reason\n") == 1)
ok("skips: a SKIP line among ok lines is seen", skips("s4", test_v1_a="ok   a\nSKIP b\n") == 1)
ok("skips: no logs is red", skips("s5") == 1)

# ---- gate: every combination of job results and scope values
RESULTS = ["success", "failure", "cancelled", "skipped", ""]
wrong = []
for combo in itertools.product(RESULTS, RESULTS, RESULTS, RESULTS, ["linux", "full", ""]):
    want = combo[:3] == ("success",) * 3 and (combo[3] == "success" or combo[3:] == ("skipped", "linux"))
    if c.gate(*combo) != want: wrong.append(combo)
ok(f"gate: all combinations {wrong[:3] or ''}", not wrong)
S = "success"
for combo, rc in [((S, S, S, S, "full"), 0), ((S, S, S, "skipped", "linux"), 0), ((S, S, S, "skipped", "full"), 1), ((S, S, S, "skipped", ""), 1),
                  ((S, S, S, "cancelled", "linux"), 1), ((S, S, S, "failure", "full"), 1), ((S, "failure", S, S, "full"), 1),
                  (("failure", S, S, "skipped", "linux"), 1), ((S, S, "failure", "skipped", ""), 1)]:
    r = subprocess.run([sys.executable, "-I", tool, "gate", *combo], check=False, capture_output=True)
    ok(f"gate: {' '.join(x or '(empty)' for x in combo)} -> exit {rc}", r.returncode == rc)
sys.exit(fail)
PY
