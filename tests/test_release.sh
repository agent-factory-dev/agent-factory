#!/usr/bin/env bash
# tools/release.py: the number worked out from changes/, what `prepare` writes, each fault `check` names, and which pull requests
# need a file in changes/. Works on small copies in a temp folder; nothing reaches GitHub.
set -u
cd "$(dirname "$0")/.."
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)" || exit 1
trap 'rm -rf "${T:?}"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
python3 -I - "$PWD" "$T" <<'PY'
import json, re, shutil, subprocess, sys
from pathlib import Path
root, tmp = Path(sys.argv[1]), Path(sys.argv[2])
fail = 0
def ok(name, good):
    global fail
    print(("ok   " if good else "FAIL ") + name)
    fail |= not good

PLUGIN, LISTING, LOG, README = ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "CHANGELOG.md", "README.md"
count = 0
def write(d, p, text): (d / p).parent.mkdir(parents=True, exist_ok=True); (d / p).write_text(text)
def copy(version="0.2.0", **changes):
    """A small repository at a version, with a file in changes/ for each keyword: name="kind" or name="whole text"."""
    global count
    count += 1
    d = tmp / f"r{count}"
    write(d, PLUGIN, '{\n  "name": "agent-factory",\n  "version": "%s",\n  "description": "Moves tickets.",\n  "skills": ["./a", "./b"]\n}\n' % version)
    write(d, LOG, f"# Changelog\n\n## v{version} (1 May 2026)\n\nOld text.\n\n## v0.1.0\n\nOlder; v9.9.9.\n")
    write(d, README, f"# Agent Factory\n\n## Early version\n\nThis is v{version}. It fits small changes.\n")
    write(d, "changes/README.md", "How to write one.\n")
    for n, text in changes.items():
        write(d, f"changes/{n}.md", text if "\n" in text else f"kind: {text}\n\nText of {n}.\n")
    (d / "tools").mkdir(); shutil.copy(root / "tools/release.py", d / "tools")
    return d
def run(d, *args):
    r = subprocess.run([sys.executable, "-I", str(d / "tools/release.py"), *args], cwd=tmp, check=False, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr
def files(d): return {str(p.relative_to(d)): p.read_text() for p in d.rglob("*") if p.is_file() and ".git" not in p.parts}
def version(d): return json.loads((d / PLUGIN).read_text())["version"]
def refused(name, d, says, *args):
    """prepare exits 1, says why, and has written nothing."""
    before = files(d); rc, out = run(d, "prepare", *args)
    ok(f"prepare refused: {name}", rc == 1 and says in out and "Traceback" not in out and files(d) == before)

# ---- the number
for start, kinds, args, want in [
    ("0.2.3", ["breaking"], [], "0.3.0"), ("0.2.3", ["new"], [], "0.3.0"), ("0.2.3", ["fixed"], [], "0.2.4"),
    ("0.2.3", ["fixed", "new", "fixed"], [], "0.3.0"), ("0.2.3", ["new", "breaking"], [], "0.3.0"), ("0.9.9", ["breaking"], [], "0.10.0"),
    ("1.2.3", ["breaking"], [], "2.0.0"), ("1.2.3", ["new"], [], "1.3.0"), ("1.2.3", ["fixed"], [], "1.2.4"),
    ("1.2.3", ["fixed", "new"], [], "1.3.0"), ("1.2.3", ["fixed", "new", "breaking"], [], "2.0.0"), ("1.2.3", ["fixed", "fixed"], [], "1.2.4"),
    ("0.2.3", ["new"], ["--candidate", "2"], "0.3.0-rc.2"), ("1.2.3", ["fixed"], ["--candidate", "1"], "1.2.4-rc.1"),
    ("0.2.3", ["fixed"], ["--first-stable"], "1.0.0"), ("0.2.3", ["fixed"], ["--first-stable", "--candidate", "1"], "1.0.0-rc.1"),
]:
    d = copy(start, **{f"c{i}": k for i, k in enumerate(kinds)})
    rc, out = run(d, "prepare", *args)
    ok(f"{start} with {', '.join(kinds)} {' '.join(args)} -> {want}", rc == 0 and version(d) == want and want in out)
    ok(f"...check passes on {want}, also with its tag", run(d, "check")[0] == 0 and run(d, "check", "--tag", f"v{want}")[0] == 0)

refused("no changes", copy(), "no changes")
refused("no changes, also for 1.0.0", copy(), "no changes", "--first-stable")
refused("1.0.0 from 1.x", copy("1.2.3", a="new"), "1.0.0", "--first-stable")
refused("from a candidate", copy("0.3.0-rc.1", a="new"), "candidate")
for name, text in [("no kind", "Only a text.\nMore.\n"), ("an unknown kind", "kind: feature\n\nText.\n"), ("no text", "kind: new\n\n"),
                   ("a list instead of sentences", "kind: new\n\n- One\n- Two\n"), ("a heading", "kind: new\n\n## v9.9.9\n")]:
    refused(f"a file with {name}", copy(good="new", bad=text), "changes/bad.md")
d = copy(a="new"); write(d, README, "This is v0.1.9. Old.\n"); refused("the places disagree", d, "README.md")
ok("a candidate number is a whole number from 1", all(run(copy(a="new"), "prepare", "--candidate", n)[0] == 2 for n in ("0", "x", "-1")))
ok("a repository is owner/name", run(copy(a="new"), "prepare", "--repo", "only-a-name")[0] == 2)

# ---- what prepare writes
d = copy(a="new", b="kind: fixed\n\nA first line\nthat goes on.\n\nA second one.\n", c="breaking")
old = files(d); rc, out = run(d, "prepare"); new = files(d)
ok("prepare writes only the four files and removes the used ones", rc == 0
   and {p for p in {*old, *new} if old.get(p) != new.get(p)} == {PLUGIN, LISTING, LOG, README, "changes/a.md", "changes/b.md", "changes/c.md"}
   and not {"changes/a.md", "changes/b.md", "changes/c.md"} & {*new})
ok("plugin.json: only the version changes", new[PLUGIN] == old[PLUGIN].replace("0.2.0", "0.3.0"))
ok("README.md: only the version changes", new[README] == old[README].replace("0.2.0", "0.3.0"))
entry = json.loads(new[LISTING])["plugins"]
ok("the listing has one entry, pinned to the tag", len(entry) == 1 and entry[0]["name"] == "agent-factory"
   and entry[0]["source"] == {"source": "github", "repo": "agent-factory-dev/agent-factory", "ref": "v0.3.0"})
section = re.fullmatch(r"# Changelog\n\n## v0\.3\.0 \(\d+ [A-Z][a-z]+ \d{4}\)\n\n(.*?)\n\n## v0\.2\.0 \(1 May 2026\)\n\nOld text\..*", new[LOG], re.DOTALL)
ok("the changelog's new section, breaking first", section and section[1] ==
   "### Breaking\n\n- Text of c.\n\n### New\n\n- Text of a.\n\n### Fixed\n\n- A first line that goes on.\n- A second one.")
refused("a second time without new changes", d, "no changes")
write(d, "changes/d.md", "kind: fixed\n\nMore.\n")
ok("a new change after a release: the next one, and the listing follows", run(d, "prepare")[0] == 0 and version(d) == "0.3.1" and '"v0.3.1"' in files(d)[LISTING] and run(d, "check")[0] == 0)
d = copy(a="new"); run(d, "prepare", "--repo", "someone/private-copy")
ok("--repo names the repository in the listing", json.loads(files(d)[LISTING])["plugins"][0]["source"]["repo"] == "someone/private-copy")

# ---- check
def prepared(): d = copy(a="new"); run(d, "prepare"); return d
def fault(name, d, *says, args=()):
    rc, out = run(d, "check", *args); lines = out.splitlines()
    ok(f"check names: {name}", rc == 1 and len(lines) == len(says) and all(line.startswith(s) for line, s in zip(lines, says)))
def change(p, a, b): d = prepared(); text = (d / p).read_text(); assert a in text; write(d, p, text.replace(a, b, 1)); return d
ok("check passes with no listing", run(copy(), "check")[0] == 0)
fault("a wrong plugin version", change(PLUGIN, "0.3.0", "0.3.1"), PLUGIN)
fault("a wrong tag in the listing", change(LISTING, "v0.3.0", "v0.2.0"), LISTING)
fault("a listing with no tag", change(LISTING, '"ref"', '"branch"'), LISTING)
fault("a wrong newest changelog section", change(LOG, "## v0.3.0", "## v0.2.9"), LOG)
fault("a newest changelog section that is no version", change(LOG, "## v0.3.0", "## Next\n\n## v0.3.0"), LOG)
fault("a wrong README version", change(README, "v0.3.0", "v0.2.0"), README)
fault("a README that states no version", change(README, "This is v0.3.0.", "Early."), README)
fault("a wrong --tag", prepared(), "tag v0.2.0", args=("--tag", "v0.2.0"))
fault("a tag without its v", prepared(), "tag 0.3.0", args=("--tag", "0.3.0"))
d = change(README, "v0.3.0", "v0.1.0"); write(d, LOG, "# Changelog\n"); fault("each of two faults", d, LOG, README)
fault("a plugin.json that is not JSON", change(PLUGIN, "{", ""), PLUGIN)
fault("two entries in the listing", change(LISTING, '"plugins": [', '"plugins": [{}, '), LISTING)
ok("this repository passes", run(root, "check")[0] == 0)

# ---- which pull requests need a file in changes/, on real git diffs
d = copy(old="fixed")
def git(*a): return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()
def commit(): git("add", "-A"); git("commit", "-qm", "x"); return git("rev-parse", "HEAD")
write(d, "control/a.py", "a = 1\nb = 2\n"); git("init", "-qb", "main"); base = commit()
def pull(files_, move=None):
    git("checkout", "-qfB", "t", base); git("clean", "-qfd")
    for p, text in files_.items(): write(d, p, text)
    if move: (d / move[1]).parent.mkdir(exist_ok=True); git("mv", *move)
    return run(d, "changes", "main", commit())
GOOD = {"changes/mine.md": "kind: new\n\nText.\n"}
for p in ["control/a.py", "bin/factory", "skills/x/SKILL.md", "agents/roles/builder.md", "templates/x.yaml", "docs/install.md", "bot/README.md", README, PLUGIN, "new-folder/x"]:
    rc, out = pull({p: "x\n"})
    ok(f"needs a file: {p}", rc == 1 and p in out and "changes/" in out)
    ok(f"...and passes with one: {p}", pull({p: "x\n", **GOOD})[0] == 0)
for p in ["tests/test_x.sh", "tests/factory/test_x.py", ".github/workflows/tests.yml", "tools/x.py", "docs/ci.md", "docs/releasing.md", "docs/README.md", "lib/README.md", "CLAUDE.md"]:
    ok(f"needs none: {p}", pull({p: "x\n"})[0] == 0)
ok("a program file beside tests still needs one", pull({"tests/test_x.sh": "x\n", "control/a.py": "x\n"})[0] == 1)
ok("a file that was there already does not count", pull({"control/a.py": "x\n", "changes/old.md": "kind: new\n\nOther.\n"})[0] == 1)
ok("neither does the folder's README", pull({"control/a.py": "x\n", "changes/README.md": "x\n"})[0] == 1)
ok("a program file moved into tests/ needs one", pull({}, move=("control/a.py", "tests/a.py"))[0] == 1)
rc, out = pull({"control/a.py": "x\n", "changes/mine.md": "kind: other\n\nText.\n"})
ok("a file that prepare could not use is refused", rc == 1 and "changes/mine.md" in out)
git("checkout", "-qfB", "t", base); run(d, "prepare"); release = commit()
ok("the pull request of a release needs none", run(d, "changes", "main", release)[0] == 0)
write(d, "control/a.py", "x\n")
ok("...unless it changes the program too", run(d, "changes", "main", commit())[0] == 1)
git("checkout", "-qf", release); write(d, PLUGIN, (d / PLUGIN).read_text().replace("./b", "./c"))
ok("...or plugin.json beyond its version", run(d, "changes", "main", commit())[0] == 1)
git("checkout", "-qf", "main"); write(d, "control/b.py", "x\n"); commit()
ok("main moved on: only the pull request's own changes count", run(d, "changes", "main", release)[0] == 0)
rc, out = run(d, "changes", "no-such-ref", release)
ok("a diff that git cannot make is refused", rc == 1 and "no-such-ref" in out)
sys.exit(fail)
PY
