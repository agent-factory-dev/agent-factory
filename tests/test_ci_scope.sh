#!/usr/bin/env bash
# tools/ci_scope.py: which PRs may skip the Mac shards, the class of each test file, which SKIPs are allowed on Linux, when the
# required check is green, and the issue a failed nightly run opens (a stand-in for gh; nothing reaches GitHub).
set -u
cd "$(dirname "$0")/.."
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)" || exit 1
trap 'rm -rf "${T:?}"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
python3 -I - "$PWD" "$T" <<'PY'
import importlib.util, itertools, json, os, re, subprocess, sys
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
CLASSES = "# a comment\nlinux test_old.sh\nmac   test_wall.sh  # why\nlinux test_v1_x.sh\n"
write("tests/classes.txt", CLASSES)
write("old/a.py", "a = 1\nb = 2\nc = 3\n"); write("control/a.py", "x\n"); write("lib/sandbox.py", "a = 1\nb = 2\nc = 3\n"); base = commit()
def diff_of(*paths):
    git("checkout", "-qB", "t", base)
    for p in paths: write(p, "new\n")
    return run("main", commit())

LINUX = ["control/a.py", "delivery/a.py", "github/a.py", "ideas/a.py", "reports/a.py", "setup/a.py", "lib/a.py", "tests/factory/fakegh/x.py", "tests/test_v1_x.sh", "core/ontology-v1/x.yaml", "templates/x.yaml", "docs/x.md",
         "agents/roles/checker.md", "lib/projects.py", "bin/factory", "bot/bot.py", "tests/test_old.sh", "tests/tmpdir.sh", "archive/lib/x.py", "tests/classes.txt",
         "tools/lint_hardcoded.py", "CLAUDE.md", "README.md", "docs/ci.md"]
for p in LINUX: ok(f"linux: {p}", diff_of(p) == (0, "linux"))
ok("linux: all of them at once", diff_of(*[p for p in LINUX if p != "tests/classes.txt"]) == (0, "linux"))
# the Mac list the deliverable names: a change to one of these waits for a Mac
MAC = {"lib/sandbox.py", "lib/wall.py", "lib/egress.py", "lib/prepare.py", "lib/starter.py",
       "delivery/session.py", "tests/factory/test_build.py", "delivery/runner.py", "control/contracts.py", "delivery/models.py",
       "control/service.py",
       "delivery/stages/build.py", "agents/roles/builder.md", "templates/launchd/starter.plist", ".github/workflows/tests.yml",
       ".github/workflows/nightly.yml", "tools/ci_scope.py", "tests/run-all.sh"}
for p in sorted(MAC): ok(f"full: on the Mac list: {p}", diff_of("control/a.py", p) == (0, "full"))
ok("full: a Mac-only test", diff_of("control/a.py", "tests/test_wall.sh") == (0, "full"))
ok("full: a part of a Mac-only test", diff_of("control/a.py", "tests/make-stub-claude.sh") == (0, "full"))
def reclass(old, new):
    git("checkout", "-qB", "t", base); write("control/a.py", "new\n"); write("tests/classes.txt", CLASSES.replace(old, new)); return run("main", commit())
ok("full: a test's class goes from linux to mac", reclass("linux test_old.sh", "mac test_old.sh") == (0, "full"))
ok("linux: a test's class goes from mac to linux", reclass("mac   test_wall.sh", "linux test_wall.sh") == (0, "linux"))
ok("full: a test file with no class", diff_of("control/a.py", "tests/test_new.sh") == (0, "full"))
for p in ["new.txt", "libs/a.py", ".github/other.yml", "docsé.md"]:
    ok(f"full: cannot be placed: {p}", diff_of("control/a.py", p) == (0, "full"))
git("checkout", "-qB", "t", base); git("mv", "lib/sandbox.py", "control/box.py")
ok("full: a file moved off the Mac list shows its old path", run("main", commit()) == (0, "full"))
git("checkout", "-qB", "t", base); git("rm", "-q", "lib/sandbox.py")
ok("full: a deleted file of the Mac list", run("main", commit()) == (0, "full"))
git("checkout", "-qB", "t", base); write("control/a.py", "pr\n"); head = commit()
git("checkout", "-q", "main"); write("lib/wall.py", "x\n"); commit()
ok("linux: main moved on; only the PR's own changes count", run("main", head) == (0, "linux"))
ok("full: empty diff", run("main", "main") == (0, "full"))
ok("full: failed diff (unknown commit)", run("no-such-ref", head) == (0, "full"))

# ---- this repository: every file the Mac list names is there
def missing(files, folders): return sorted(p for p in [*files, *folders] if not (Path(root) / p).exists())
ok(f"every listed file and folder exists {missing(c.MAC_FILES, c.MAC_FOLDERS + c.FOLDERS) or ''}", not missing(c.MAC_FILES, c.MAC_FOLDERS + c.FOLDERS) and not missing(c.ROOT_FILES, ()))
ok("a listed file that does not exist is found", missing({*c.MAC_FILES, "control/gone.py"}, ()) == ["control/gone.py"])

# ---- this repository: every test file has a class
known, bad = c.classes(root)
ok(f"every test file has a class {bad or ''}", not bad)
helpers = [Path(p).name for p in c.MAC_FILES if re.fullmatch(r"tests/(fixtures/)?[^/]*", p) and p != "tests/run-all.sh"]
used = [f"{n}: {h}" for n, k in known.items() if k == "linux" and n != "test_ci_scope.sh" and (Path(root) / "tests" / n).exists()
        for h in helpers if re.search(rf"(?<![\w-]){re.escape(h)}", (Path(root) / "tests" / n).read_text())]
ok(f"no Linux test uses a helper that is on the Mac list {used or ''}", not used)

# ---- tests: the class list
def listed(name, text, *tests, cls="linux"):
    d = tmp / name; (d / "tests").mkdir(parents=True); (d / "tests/classes.txt").write_text(text)
    for n in tests: (d / "tests" / n).write_text("")
    r = subprocess.run([sys.executable, "-I", tool, "tests", cls], cwd=d, check=False, capture_output=True, text=True)
    return r.returncode, r.stdout.split(), r.stderr
FILES = ("test_old.sh", "test_wall.sh", "test_v1_x.sh", "helper.sh", "run-all.sh")
ok("tests linux", listed("c1", CLASSES, *FILES)[:2] == (0, ["test_old.sh", "test_v1_x.sh"]))
ok("tests mac", listed("c2", CLASSES, *FILES, cls="mac")[:2] == (0, ["test_wall.sh"]))
r = listed("c3", CLASSES, *FILES, "test_new.py")
ok("a new test file with no class is red, and the message says what to do", r[0] == 1 and "test_new.py has no class" in r[2] and "tests/classes.txt" in r[2])
ok("an unknown class is red", listed("c4", "both test_old.sh\n")[0] == 1)
ok("a test listed twice is red", listed("c5", "linux test_old.sh\nmac test_old.sh\n")[0] == 1)

# ---- run-all --class: the Linux job's list, and red when a test has no class
def run_all(name, text):
    d = tmp / name; (d / "tests").mkdir(parents=True); (d / "tools").mkdir(); (d / "tests/classes.txt").write_text(text)
    for f in ("tests/run-all.sh", "tools/ci_scope.py"): (d / f).write_bytes((Path(root) / f).read_bytes())
    for n in ("test_a.sh", "test_b.sh"): (d / "tests" / n).write_text(f"echo 'ok   {n}'\n")
    r = subprocess.run(["bash", str(d / "tests/run-all.sh"), "--class", "linux"], check=False, capture_output=True, text=True, env={**os.environ, "TMPDIR": str(d)})
    return r.returncode, re.findall(r"^PASS (\S+)", r.stdout, re.MULTILINE)
ok("run-all --class linux runs the Linux tests only", run_all("r1", "linux test_a.sh\nmac test_b.sh\n") == (0, ["test_a.sh"]))
ok("run-all --class linux: a test with no class stops it", run_all("r2", "linux test_a.sh\n") == (1, []))
ok("run-all --class linux: no Linux test is red", run_all("r3", "mac test_a.sh\nmac test_b.sh\n") == (1, []))

ok("run-all --class with no class name is refused", subprocess.run(["bash", root + "/tests/run-all.sh", "--class"], check=False, capture_output=True).returncode == 2)

# ---- skips
def skips(name, **logs):
    d = tmp / name; d.mkdir()
    for n, text in logs.items(): (d / f"{n}.sh.log").write_text(text)
    return subprocess.run([sys.executable, "-I", tool, "skips", str(d)], cwd=repo, check=False, capture_output=True).returncode
git("checkout", "-q", "main")
ok("skips: none is fine", skips("s1", test_old="ok   a\n") == 0)
ok("skips: a Mac-only test may skip", skips("s2", test_old="ok   a\n", test_wall="SKIP: no sandbox-exec\n") == 0)
ok("skips: any other test may not", skips("s3", test_old="SKIP: no reason\n") == 1)
ok("skips: a SKIP line among ok lines is seen", skips("s4", test_old="ok   a\nSKIP b\n") == 1)
ok("skips: no logs is red", skips("s5") == 1)

# ---- report: the issue a failed nightly run opens, with a stand-in for gh that keeps its arguments
stub = tmp / "stub"; stub.mkdir()
(stub / "gh").write_text(f"""#!{sys.executable}
import json, os, sys
with open(os.environ["GH_LOG"], "a") as f: f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "api": print(os.environ["GH_ISSUES"])
""")
(stub / "gh").chmod(0o755)
def report(name, issues, **shards):
    d = tmp / name; d.mkdir(); log = d / "gh.log"
    for n, text in shards.items(): (d / f"{n.replace('_', '-')}.txt").write_text(text)
    env = {**os.environ, "PATH": f"{stub}:{os.environ['PATH']}", "GH_LOG": str(log), "GH_ISSUES": json.dumps(issues)}
    r = subprocess.run([sys.executable, "-I", tool, "report", str(d), "2", "https://run"], check=False, capture_output=True, text=True, env=env)
    return r.returncode, [json.loads(l) for l in log.read_text().splitlines()]
GOOD = "tests 9  failed 0  skipped 0\n"
RED = "FAIL test_09_wall.sh                ok  61  FAIL 12    27s  exit 1\n  | FAILED: test_inner.sh  log\ntests 9  failed 2  skipped 0\nFAILED: test_09_wall.sh  log: x\nFAILED: test_31_prepare.sh  log: y\n"
rc, calls = report("n1", [{"number": 4, "title": "another"}], shard_1=GOOD, shard_2=RED)
ok("report: no open issue: one is opened", rc == 0 and len(calls) == 2 and calls[1][:4] == ["issue", "create", "--title", c.ISSUE_TITLE])
body = calls[-1][-1]
ok("report: it names the failing tests and the run", re.findall(r"`(test_\S+)`", body) == ["test_09_wall.sh", "test_31_prepare.sh"] and "https://run" in body)
ok("report: only the workflow's own open issues are looked at", "state=open&creator=github-actions%5Bbot%5D" in calls[0][1])
rc, calls = report("n2", [{"number": 4, "title": "another"}, {"number": 7, "title": c.ISSUE_TITLE}], shard_1=RED, shard_2=GOOD)
ok("report: already open: a comment on it, no second issue", rc == 0 and len(calls) == 2 and calls[1][:3] == ["issue", "comment", "7"] and "test_09_wall.sh" in calls[1][-1])
rc, calls = report("n3", [], shard_1=GOOD)
ok("report: a shard with no output is named", rc == 0 and "shard 2 of 2 did not finish" in calls[-1][-1])
rc, calls = report("n4", [], shard_1=GOOD, shard_2="PASS test_02_config.sh  ok  10  FAIL  0\nFAIL test_09_wall.sh  ok   1  FAIL  1    9s  timed out\n")
ok("report: a shard that was stopped names the tests that had failed", rc == 0 and re.findall(r"`(test_\S+)`", calls[-1][-1]) == ["test_09_wall.sh"] and "shard 2 of 2 did not finish" in calls[-1][-1])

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
