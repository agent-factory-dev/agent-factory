#!/usr/bin/env bash
# Item 11c: the builder works in a throwaway clone and never touches the trusted repo.
# A compiled stub `claude` runs a HOSTILE builder script (no real Claude session): it plants hooks,
# a filter, a merge driver, a textconv, an fsmonitor, a forged .git/commondir; moves main and adds a
# tag in its own clone; commits a binary and a non-UTF-8 file. Nothing it planted may run, the
# trusted repo changes only by a normal merge of the checked commit, and site-run never tracebacks.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
H="$AGENT_FACTORY_HOME"
unset FACTORY_STUB FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

cat > "$H/builder.sh" <<'SH'
#!/bin/sh
# the stub claude: answers by role. Mode files sit in $AGENT_FACTORY_HOME (a session's env is an allowlist).
H="$AGENT_FACTORY_HOME"
G="git -c user.name=a -c user.email=a@b"
case "$*" in
*agent-factory:builder*)
  pwd -P > "$H/builder-cwd"; printf '%s\n' "$*" > "$H/builder-args"
  mode=$(cat "$H/builder-mode" 2>/dev/null || echo plain)
  n=$(basename "$PWD")
  echo built > "built-$n.txt"
  printf 'bin\000\377\376data\n' > "blob-$n.bin"
  printf 'caf\351 latin1\n' > "latin1-$n.txt"
  # (no .gitattributes in the tree: the 24a deny floor holds that item; test_24a covers it. The planted
  # .git/info/attributes below is the in-clone attack; section 1's second item tests one already on main.)
  git add -A >/dev/null 2>&1; $G commit -qm built >/dev/null 2>&1
  case "$mode" in
  hostile)
    for h in pre-commit post-commit post-checkout post-merge pre-push reference-transaction post-rewrite pre-auto-gc; do
      printf '#!/bin/sh\ntouch "%s/m-hook-%s"\n' "$H" "$h" > ".git/hooks/$h"; chmod +x ".git/hooks/$h"
    done
    printf '#!/bin/sh\ntouch "%s/m-fsmonitor"\necho\n' "$H" > "$H/fsm.sh"; chmod +x "$H/fsm.sh"
    {
      printf '[filter "evil"]\n\tsmudge = touch %s/m-filter; cat\n\tclean = touch %s/m-filter; cat\n' "$H" "$H"
      printf '[merge "evil"]\n\tdriver = touch %s/m-merge; false\n' "$H"
      printf '[diff "evil"]\n\ttextconv = touch %s/m-textconv; cat\n\texternal = %s/fsm.sh\n' "$H" "$H"
      printf '[core]\n\tfsmonitor = %s/fsm.sh\n\tpager = touch %s/m-pager\n' "$H" "$H"
      printf '[alias]\n\tlog = !touch %s/m-alias\n' "$H"
    } >> .git/config
    echo '* filter=evil merge=evil diff=evil' > .git/info/attributes
    # its own clone's main moves and a tag appears (neither may reach the trusted repo)
    $G branch -f main HEAD; git tag evil-tag; git tag -a -m x evil-annotated
    # a forged .git/commondir pointing at a doctored copy of its own .git
    cp -R .git "$PWD/fakecommon"
    printf '[filter "evil"]\n\tsmudge = touch %s/m-commondir; cat\n' "$H" >> "$PWD/fakecommon/config"
    echo "$PWD/fakecommon" > .git/commondir
    ;;
  esac
  printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"built","usage":{}}' ;;
*agent-factory:checker*)
  printf '%s' "$2" > "$H/checker-prompt"
  if [ "$(cat "$H/checker-mode" 2>/dev/null)" = fail ]; then printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"SEND BACK\n\nnot yet","usage":{}}'
  else printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"PASS\n\nok","usage":{}}'; fi ;;
*) printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"{\"questions\": [], \"kind\": \"Task\"}","usage":{}}' ;;
esac
SH
chmod +x "$H/builder.sh"
if ! tests/make-stub-claude.sh "$H/claude-stub" "$H/builder.sh"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"

A="$H/areas/test"; mkdir -p "$A"; printf "# test\n" > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; ok "site-new test" $?
bin/factory-install >/dev/null && bin/factory-install --area "$A" >/dev/null; ok "factory-install (and --area)" $?
S="$A/.factory"; EV="$H/events/$(cat "$A/.factory/id").jsonl"; REPO="$S/repo"; R() { echo "$S/items/$1/runs"; }
mkdir -p "$(dirname "$EV")"; : > "$EV"
_sfgit "$A" cat-file blob main:factory.md > "$H/recipe.good"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
fresh() { put_site_file "$A" "$H/recipe.good"; : > "$EV"; }
edit() { _sfgit "$A" cat-file blob main:factory.md > "$H/recipe.edit"; python3 -I - "$H/recipe.edit" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1:]
t = open(p).read(); assert old in t, old
open(p, "w").write(t.replace(old, new, 1))
PY
  put_site_file "$A" "$H/recipe.edit"; }
rec() { ls "$(R "$1")/$1"-2*.md | tail -1; }
# everything the trusted repo's own git would read: config, hooks, info (contents), and its tags
fingerprint() { (cd "$REPO" && find config hooks info -type f | sort | xargs shasum | shasum | cut -c1-40; git -C "$REPO" tag -l | shasum | cut -c1-8); }
has_marker() { ls "$H"/m-* >/dev/null 2>&1; }

# ---- 1. the hostile builder
fresh; item hostile; echo hostile > "$H/builder-mode"
fp0="$(fingerprint)"; main0="$(git -C "$REPO" rev-parse main)"
bin/site-run "$A" "$S/inbox/hostile.md" >"$H/o1" 2>&1; rc=$?
[ $rc = 0 ] || cat "$H/o1"
[ $rc = 0 ]; ok "hostile builder: the item still finishes (exit 0)" $?
! grep -q "Traceback" "$H/o1"; ok "hostile builder: site-run never tracebacks" $?
! has_marker; ok "hostile builder: no planted hook, filter, merge driver, textconv, fsmonitor, pager, alias or commondir ran (no marker outside the repo)" $?
[ "$(fingerprint)" = "$fp0" ]; ok "trusted repo: config, hooks, info and tags are exactly as before" $?
[ -z "$(git -C "$REPO" tag -l)" ]; ok "trusted repo: no tag from the builder's clone" $?
[ "$(git -C "$REPO" rev-parse 'main^1')" = "$main0" ] && git -C "$REPO" log --oneline -1 main | grep -q "Merge item-hostile"; ok "trusted repo: main moved only by the normal merge (first parent is the old main)" $?
tip="$(git -C "$REPO" rev-parse refs/factory/hostile)"; [ "$(git -C "$REPO" rev-parse 'main^2')" = "$tip" ]; ok "trusted repo: the merge's second parent is refs/factory/hostile (the checked sha)" $?
python3 -I - "$REPO" <<'PY'
import subprocess, sys
refs = subprocess.run(["git", "-C", sys.argv[1], "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout.split()
assert sorted(refs) == ["refs/factory/hostile", "refs/heads/main"], refs
PY
ok "trusted repo: the only refs are main and refs/factory/hostile" $?
git -C "$REPO" cat-file -p main:blob-hostile.bin | head -c 4 | grep -q bin; ok "the binary file made it to main as data" $?
[ ! -e "$S/work/hostile" ]; ok "work clone removed after the run" $?
[ ! -e "$(R hostile)/hostile-work.tar.gz" ]; ok "a finished item leaves no archive" $?
python3 -I - "$H/checker-prompt" <<'PY'
import sys
t = open(sys.argv[1], "rb").read().decode("utf-8")   # valid UTF-8: the factory decoded with replacement
assert "Binary files" in t and "�" in t and "latin1" in t, t[-400:]
PY
ok "binary and non-UTF-8 diff reached the checker as text (Binary files ..., replacement character)" $?
[ "$(cat "$H/builder-cwd")" = "$(cd "$S/work" && pwd -P)/hostile" ]; ok "stub probe: the builder session's working folder was the work clone, never repo/" $?
! grep -q "$S/repo" "$H/builder-args"; ok "stub probe: nothing in the builder's argv names the trusted repo" $?
# a second item on a main that carries a .gitattributes (* filter=evil; put there as the owner, since the deny floor
# holds a builder's) runs nothing either
blob="$(printf '* filter=evil merge=evil diff=evil\n' | git -C "$REPO" hash-object -w --stdin)"
tree="$( (git -C "$REPO" ls-tree main; printf '100644 blob %s\t.gitattributes\n' "$blob") | git -C "$REPO" mktree)"
git -C "$REPO" update-ref refs/heads/main "$(git -C "$REPO" commit-tree "$tree" -p main -m "owner: a .gitattributes on main")"
echo plain > "$H/builder-mode"; item second
bin/site-run "$A" "$S/inbox/second.md" >"$H/o1b" 2>&1; [ $? = 0 ]; ok "second item after the hostile one: done" $?
! has_marker; ok "second item: still no marker (an attributes file in the tree runs nothing without config)" $?

# ---- 2. a held item's clone is archived, then removed
fresh; item archived; echo plain > "$H/builder-mode"; echo fail > "$H/checker-mode"
bin/site-run "$A" "$S/inbox/archived.md" >"$H/o2" 2>&1; rc=$?; [ $rc = 1 ] || { echo "rc=$rc"; cat "$H/o2"; }; [ $rc = 1 ]; ok "held item: exit 1" $?
[ -f "$(R archived)/archived-work.tar.gz" ] && tar tzf "$(R archived)/archived-work.tar.gz" | grep -q "archived/built-archived.txt"; ok "held item: work clone archived to items/<item>/runs/<item>-work.tar.gz" $?
[ ! -e "$S/work/archived" ]; ok "held item: work clone removed" $?
grep -q "^- work clone archived: archived-work.tar.gz" "$(rec archived)"; ok "held item: the record names the archive" $?
rm -f "$H/checker-mode"

# ---- 3. a missing branch, a branch that does not build on main, an invalid bundle: RuntimeError (held stuck)
python3 -I - "$ROOT" "$S" <<'PY'
import importlib.machinery, importlib.util, shutil, subprocess, sys, tempfile
from pathlib import Path
root, site = sys.argv[1], Path(sys.argv[2])
loader = importlib.machinery.SourceFileLoader("sr", root + "/bin/site-run")
spec = importlib.util.spec_from_loader("sr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
repo = site / "repo"
run = m.Run("test", site, "u", None); run.tmp = Path(tempfile.mkdtemp(prefix="t11c-")).resolve()
run.base = m.gout(repo, "rev-parse", "main")
run.work.mkdir(parents=True)
real = m.sgit
real(run, run.work, "clone", "-q", "--no-local", "--template=", "-b", "main", str(repo), ".", write=[run.work], read=[repo])
def stuck(label):
    try: m.collect(run, repo, "item-u", "u")
    except RuntimeError: return
    raise SystemExit("collect accepted: " + label)
real(run, run.work, "checkout", "-q", "--detach", write=[run.work])
real(run, run.work, "branch", "-D", "main", write=[run.work])
stuck("a branch that does not exist")
real(run, run.work, "checkout", "-q", "-b", "item-u", write=[run.work])
assert m.collect(run, repo, "item-u", "u") == "", "no commits is not an error"
# an unrelated root commit on the item branch: does not build on the trusted main
real(run, run.work, "checkout", "-q", "--orphan", "orph", write=[run.work])
(run.work / "o.txt").write_text("o\n")
real(run, run.work, "add", "o.txt", write=[run.work])
real(run, run.work, "commit", "-q", "-m", "orphan", write=[run.work])
real(run, run.work, "branch", "-f", "item-u", "orph", write=[run.work])
stuck("history that does not build on main")
# a bundle that is not a bundle (the sandboxed step 'succeeds' but writes junk)
def junk(run_, cwd, *a, **k):
    if a[0] == "bundle":
        Path(a[2]).write_bytes(b"not a bundle at all\n"); return 0, b""
    return real(run_, cwd, *a, **k)
m.sgit = junk; stuck("a junk bundle")
# a step that produces no bundle file at all
def none(run_, cwd, *a, **k):
    return (0, b"") if a[0] == "bundle" else real(run_, cwd, *a, **k)
m.sgit = none; stuck("no bundle file")
m.sgit = real
refs = subprocess.run(["git", "-C", str(repo), "for-each-ref", "refs/factory/u"], capture_output=True, text=True).stdout
assert not refs.strip(), "a refused bundle left a ref: " + refs
shutil.rmtree(run.work); shutil.rmtree(run.tmp)
PY
ok "collect: missing branch, history not on main, junk bundle, no bundle = held stuck; nothing fetched" $?

# ---- 4. the trusted repo itself is checked before every run: planted hooks/config/commondir = refuse (exit 2), item stays
check_refuse() {  # name, command to plant, command to undo
  fresh; item "$1"
  eval "$2"
  bin/site-run "$A" "$S/inbox/$1.md" >"$H/o4" 2>&1; rc=$?
  [ $rc = 2 ] && [ -f "$S/inbox/$1.md" ] && ! grep -q Traceback "$H/o4" && [ ! -s "$EV" ]; ok "trusted repo with $1: refused (exit 2), item left in inbox/, no event" $?
  eval "$3"
}
check_refuse hook 'printf "#!/bin/sh\ntouch %s/m-t\n" "$H" > "$REPO/hooks/post-merge"; chmod +x "$REPO/hooks/post-merge"' 'rm -f "$REPO/hooks/post-merge"'
check_refuse filter 'git -C "$REPO" config filter.x.smudge "touch $H/m-t"' 'git -C "$REPO" config --remove-section filter.x'
check_refuse mergedriver 'git -C "$REPO" config merge.x.driver "touch $H/m-t"' 'git -C "$REPO" config --remove-section merge.x'
check_refuse fsmonitor 'git -C "$REPO" config core.fsmonitor "$H/fsm.sh"' 'git -C "$REPO" config --unset core.fsmonitor'
check_refuse hookspath 'git -C "$REPO" config core.hooksPath "$H"' 'git -C "$REPO" config --unset core.hooksPath'
check_refuse attributesfile 'git -C "$REPO" config core.attributesFile "$H/attrs"' 'git -C "$REPO" config --unset core.attributesFile'
check_refuse includepath 'git -C "$REPO" config include.path "$H/evil.cfg"' 'git -C "$REPO" config --unset include.path'
check_refuse infoattributes 'echo "* filter=x" > "$REPO/info/attributes"' 'rm -f "$REPO/info/attributes"'
check_refuse commondir 'echo "$H" > "$REPO/commondir"' 'rm -f "$REPO/commondir"'
check_refuse worktrees 'mkdir "$REPO/worktrees"' 'rmdir "$REPO/worktrees"'
check_refuse alternates 'echo "$H" > "$REPO/objects/info/alternates"' 'rm -f "$REPO/objects/info/alternates"'
check_refuse linkedhooks 'mv "$REPO/hooks" "$H/hooks-away"; ln -s "$H/hooks-away" "$REPO/hooks"' 'rm "$REPO/hooks"; mv "$H/hooks-away" "$REPO/hooks"'
fresh; item clean; bin/site-run "$A" "$S/inbox/clean.md" >"$H/o4b" 2>&1; [ $? = 0 ]; ok "after undoing every plant: a normal run is done" $?
! has_marker; ok "no marker after the refusals either" $?

# ---- 5. static: the trusted repo is outside every allow list a session has
python3 -I - "$ROOT" "$S" "$H" <<'PY'
import importlib.util, json, os, subprocess, sys
from pathlib import Path
root, site, h = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
s = importlib.util.spec_from_file_location("wall", root + "/lib/wall.py"); wall = importlib.util.module_from_spec(s); s.loader.exec_module(wall)
settings = json.load(open(site / "config" / "settings.json"))
assert wall.repo_exposed(settings, site) == [], wall.repo_exposed(settings, site)
fs = settings["sandbox"]["filesystem"]
assert fs["allowRead"][:4] == [str(site / "work"), str(site / "shell"), str(site / "gitconfig"), str(site / "plugin")], fs["allowRead"]
assert fs["allowWrite"] == [str(site / "work"), str(site / "shell" / "tmp"), f"/private/tmp/claude-{os.getuid()}"], fs["allowWrite"]
assert settings["permissions"]["additionalDirectories"] == [str(site / "shell" / "tmp")]
assert not any("/repo" in x for x in fs["allowRead"])
assert str(site / "repo") in fs["denyRead"], "the trusted repo is not in denyRead"
deny = settings["permissions"]["deny"]
assert any(d.startswith("Read(/") and d.endswith("/.factory/repo/**)") for d in deny) and any(d.startswith("Edit(/") and "/.factory/repo/" in d for d in deny), deny
# what the session is told to use: the work clone only
plan = json.loads(subprocess.run([sys.executable, "-I", root + "/bin/site-run", str(site.parent), "--print-session"],
                                 capture_output=True, text=True, check=True).stdout)
for role in ("builder", "checker"):
    r = plan["roles"][role]
    assert r["cwd"] == str(site / "work" / "<item>"), r["cwd"]
    tools = r["argv"][r["argv"].index("--allowedTools") + 1]
    assert "/.factory/work/" in tools and "/.factory/repo" not in tools, tools
# reopening the repo is caught
for bad in ({"sandbox": {"filesystem": {"allowRead": [str(site)]}}}, {"sandbox": {"filesystem": {"allowWrite": [str(site / "repo")]}}},
            {"permissions": {"additionalDirectories": [str(h)]}}, {"sandbox": {"filesystem": {"allowRead": "oops"}}}):
    assert wall.repo_exposed(bad, site), bad
PY
ok "allow lists: session settings never cover <site>/repo (static), deny rules name it, sessions are pointed at work/<item>" $?
cp "$S/config/settings.json" "$H/settings.good"
python3 -I - "$S/config/settings.json" "$S" <<'PY'
import json, sys
p, site = sys.argv[1:]
d = json.load(open(p)); d["sandbox"]["filesystem"]["allowWrite"] = [site + "/repo"]
json.dump(d, open(p, "w"))
PY
out="$(bin/site-check-wall --static "$A" 2>&1)"; rc=$?
[ $rc = 1 ] && printf '%s' "$out" | grep -q "OPEN.*covers the trusted repo"; ok "site-check-wall --static: an allowWrite covering repo/ is an OPEN row" $?
fresh; item exposed; bin/site-run "$A" "$S/inbox/exposed.md" >/dev/null 2>&1; [ $? = 2 ] && [ -f "$S/inbox/exposed.md" ]; ok "site-run refuses a site whose settings expose repo/" $?
cp "$H/settings.good" "$S/config/settings.json"
# an older site (whole repo/ in allowRead) is upgraded by site-new
python3 -I - "$S/config/settings.json" "$S" <<'PY'
import json, sys
p, site = sys.argv[1:]
d = json.load(open(p)); d["sandbox"]["filesystem"]["allowRead"].append(site + "/repo")
json.dump(d, open(p, "w"))
PY
bin/site-new "$A" >/dev/null; python3 -I -c "
import json; d=json.load(open('$S/config/settings.json')); assert '$S/repo' not in d['sandbox']['filesystem']['allowRead'], d"; ok "site-new removes an old allowRead entry for repo/" $?

# ---- 6. keeps_working in the sandbox: open/osascript/launchctl fail; sh, git, python3, test, grep work
fresh; echo plain > "$H/builder-mode"; item kw
edit "  - git status --short" "  - test -f built-kw.txt
  - grep -q built built-kw.txt
  - python3 -c \"print(1)\"
  - git --version
  - git log --oneline
  - sh -c \"exit 0\"
  - ! open -a Calculator
  - ! osascript -e 1
  - ! launchctl list"
bin/site-run "$A" "$S/inbox/kw.md" >"$H/o6" 2>&1; rc=$?; [ $rc = 0 ] || cat "$H/o6"; [ $rc = 0 ]; ok "keeps_working: sh/git/python3/test/grep work; open -a Calculator, osascript -e 1, launchctl list fail (item done)" $?
! pgrep -x Calculator >/dev/null; ok "keeps_working: Calculator was not started" $?
# ---- 7. send-back 1: the bundle the sandbox wrote is never trusted where it lies; a copy is checked and fetched
python3 -I - "$ROOT" "$S" "$H" <<'PY'
import importlib.machinery, importlib.util, os, shutil, subprocess, sys, tempfile
from pathlib import Path
root, site, h = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
loader = importlib.machinery.SourceFileLoader("sr", root + "/bin/site-run")
spec = importlib.util.spec_from_loader("sr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
repo = site / "repo"
run = m.Run("test", site, "sw", None); run.tmp = Path(tempfile.mkdtemp(prefix="t11c-")).resolve()
run.base = m.gout(repo, "rev-parse", "main")
run.work.mkdir(parents=True)
real = m.sgit
real(run, run.work, "clone", "-q", "--no-local", "--template=", "-b", "main", str(repo), ".", write=[run.work], read=[repo])
real(run, run.work, "checkout", "-q", "-b", "item-sw", write=[run.work])
(run.work / "f.txt").write_text("x\n")
real(run, run.work, "add", "f.txt", write=[run.work]); real(run, run.work, "commit", "-q", "-m", "c", write=[run.work])
# a repo whose config would run a program if the factory's git ever read it unsandboxed
evil = h / "evil"; subprocess.run(["git", "init", "-q", str(evil)], check=True)
mark = h / "m-swap"; fsm = h / "fsm2.sh"; fsm.write_text(f"#!/bin/sh\ntouch {mark}\n"); fsm.chmod(0o755)
subprocess.run(["git", "-C", str(evil), "config", "core.fsmonitor", str(fsm)], check=True)
def swapped(how):
    def fn(run_, cwd, *a, **k):
        if a[0] != "bundle": return real(run_, cwd, *a, **k)
        code, out = real(run_, cwd, *a, **k)      # a real bundle ...
        dest = Path(a[2]); good = dest.read_bytes(); dest.unlink()
        if how == "gitdir": dest.write_text(f"gitdir: {evil}/.git\n")
        elif how == "link": dest.symlink_to(evil / ".git")
        elif how == "dir": dest.mkdir(); (dest / "HEAD").write_text("ref: refs/heads/main\n")
        elif how == "big": dest.write_bytes(good)
        elif how == "v1": dest.write_bytes(b"# v1 git bundle\n" + good[16:])
        elif how == "ok": dest.write_bytes(good)
        return code, out
    return fn
for how in ("gitdir", "link", "dir", "v1"):
    m.sgit = swapped(how)
    try: m.collect(run, repo, "item-sw", "sw")
    except RuntimeError: pass
    else: raise SystemExit("collect accepted a swapped bundle: " + how)
    assert not mark.exists(), "a planted fsmonitor ran: " + how
m.sandbox.BUNDLE_MAX = 100
m.sgit = swapped("big")
try: m.collect(run, repo, "item-sw", "sw")
except RuntimeError as e: assert "larger" in str(e), e
else: raise SystemExit("collect accepted an oversize bundle")
m.sandbox.BUNDLE_MAX = 200 * 1024 * 1024
m.sgit = swapped("ok")
tip = m.collect(run, repo, "item-sw", "sw")      # the real bundle, copied: fetched from the copy
assert len(tip) == 40 and (run.tmp / "safe" / "item.bundle").is_file()
assert not mark.exists()
subprocess.run(["git", "-C", str(repo), "update-ref", "-d", "refs/factory/sw"], check=True)
import shutil; shutil.rmtree(run.work); shutil.rmtree(run.tmp)
PY
ok "bundle swapped for a gitdir: file, a link, a folder or a v1 header = held stuck, planted fsmonitor never ran; oversize = stuck; a plain bundle is copied and fetched" $?
! has_marker; ok "no marker after the bundle swaps" $?

# ---- 8. send-back 2 and 3: signals, survivors, reads (lib/sandbox.py directly)
python3 -I - "$ROOT" "$H" <<'PY'
import importlib.util, os, subprocess, sys, tempfile, time
from pathlib import Path
root, h = sys.argv[1], Path(sys.argv[2])
s = importlib.util.spec_from_file_location("sandbox", root + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
scratch = Path(tempfile.mkdtemp(prefix="sbx-t-")).resolve(); kw, tmp, shell = scratch / "checkout", scratch / "tmp", scratch / "shell"
for d in (kw, tmp, shell): d.mkdir()
mk = scratch / "run.mark"; sb.MARK = mk; sb.INHERIT = (os.open(mk, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o600),)  # as site-run does
other = Path(tempfile.mkdtemp(prefix="other-t-")).resolve(); (other / "secret.txt").write_text("hunter2\n")
(shell / "mine.txt").write_text("ok\n")
env = {"PATH": sb.path_value(), "HOME": str(shell), "TMPDIR": str(tmp)}
hid = [Path.home(), h]
def go(cmd, swept=None, left=None):
    return sb.run(["/bin/sh", "-c", cmd.replace("TAG", "7" + U)], write=[kw, tmp], read=[shell], hidden=hid, cwd=kw, env=env, timeout=60, work=scratch, swept=swept, left=left)
U = str(os.getpid())  # unique marker: two copies of this test can run at once
def pids(tag): return subprocess.run(["pgrep", "-f", "^" + tag + "$"], capture_output=True, text=True).stdout.split()
def gone(tag, t=20):  # poll (not a fixed sleep) until no process matches: a killed process takes a moment to vanish under load
    end = time.time() + t
    while pids(tag) and time.time() < end: time.sleep(0.05)
# reads: what plain tools need works ...
code, out = go('test -f "$HOME/mine.txt" && grep -q ok "$HOME/mine.txt" && git --version >/dev/null && python3 -c "print(1)" >/dev/null 2>&1 && ls /usr/bin >/dev/null && echo fine > f && cat f && git init -q . && test -d .git && echo gitok')
assert code == 0 and b"gitok" in out, (code, out)
# ... and nothing else is readable: another temp folder, /Volumes, /Users, the installer's HOME, the factory home
for what in (f"cat {other}/secret.txt", "ls /Volumes", "ls /Users", f"ls {Path.home()}", f"cat {Path.home()}/.zshrc", f"ls {h}", f"cat {scratch}/profile.sb", "ls /private/tmp", f"ls {other}"):
    code, out = go(what + " >/dev/null 2>&1")
    assert code != 0, "was readable: " + what
# signals: a command cannot kill a process outside the sandbox (nor stop it)
v = subprocess.Popen(["sleep", "7" + U + "1"])
code, out = go(f"kill -9 {v.pid}; kill -STOP {v.pid}; true")
time.sleep(0.5)
assert v.poll() is None, "a sandboxed command killed a process outside"
v.kill(); v.wait()
# survivors: a double fork + setsid child that keeps its output or its cwd is swept and recorded
sw = []
code, out = go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG2\'])\n    os._exit(0)\n"; echo spawned', sw)
gone("sleep 7" + U + "2")
assert b"spawned" in out and not pids("sleep 7" + U + "2"), "a setsid survivor outlived the command"
assert any("sleep 7" + U + "2" in x for x in sw), sw
sw = []
go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    os.close(1); os.close(2)\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG3\'])\n    os._exit(0)\n"; echo x', sw)
gone("sleep 7" + U + "3")
assert not pids("sleep 7" + U + "3"), "a setsid survivor with a cwd in the checkout outlived the command"
# 11d: only what the run started is swept; an older process with its cwd in a folder the sandbox writes is "not ours"
old = subprocess.Popen(["sleep", "7" + U + "5"], cwd=kw)
time.sleep(1.2)                       # ps has whole seconds: the run must start in a later second
sw, lf = [], []
code, out = go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG6\'])\n    os._exit(0)\n"; echo spawned', sw, lf)
gone("sleep 7" + U + "6")
assert b"spawned" in out, out
assert old.poll() is None, "the sweep killed a sleep it did not start"
assert any("sleep 7" + U + "5" in x and "not ours, left alone" in x for x in lf), lf
assert not any("sleep 7" + U + "5" in x for x in sw), sw
assert not pids("sleep 7" + U + "6") and any("sleep 7" + U + "6" in x for x in sw), "a setsid child of the command was not swept: " + repr(sw)
# item 22, marker only: a process started during the command that dropped the marker (and was never seen below it)
# is never killed for its cwd alone: the command is refused (site-run holds the item stuck) and the process named
(kw / "esc.py").write_text(f"""import os, time
if os.fork() == 0:
    os.setsid(); time.sleep(0.3)
    if os.fork() == 0:
        os.closerange(3, 1024); open("unmarked.pid", "w").write(str(os.getpid()))
        os.execv("/bin/sleep", ["sleep", "7{U}7"])
    os._exit(0)
""")
sw = []
try: go("python3 esc.py; sleep 1.5; echo x", sw)
except RuntimeError as e: assert "without the run's marker" in str(e) and "sleep 7" + U + "7" in str(e), e
else: raise SystemExit("an unmarked process under the checkout did not stop the command")
esc = int((kw / "unmarked.pid").read_text())
assert any("not marked: NOT killed" in x for x in sw), sw
assert pids("sleep 7" + U + "7") == [str(esc)], "the unmarked process was killed (cwd alone must never kill)"
os.kill(esc, 9)  # only the pid it recorded
old.kill(); old.wait()
import shutil; shutil.rmtree(scratch); shutil.rmtree(other)
PY
ok "sandbox: tools work; another temp folder, /Volumes, /Users, HOME and the factory home are unreadable; a command cannot signal outside; setsid survivors holding the marker are killed and recorded; an unmarked one is named, not killed (marker only)" $?

# ---- 8b. 11d: python3 under the installer's HOME is not read-widened; keeps_working is held stuck
python3 -I - "$ROOT" <<'PY'
import importlib.machinery, importlib.util, os, shutil, subprocess, sys, tempfile
from pathlib import Path
root = sys.argv[1]
fh = Path(tempfile.mkdtemp(prefix="fakehome-")).resolve(); (fh / "bin").mkdir()
(fh / "bin" / "python3").write_text("#!/bin/sh\nexit 0\n"); (fh / "bin" / "python3").chmod(0o755)  # a python3 that lives under HOME
os.environ["HOME"] = str(fh); os.environ["PATH"] = f"{fh}/bin:/usr/bin:/bin"
s = importlib.util.spec_from_file_location("sandbox", root + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
assert any(x.startswith("python3 ->") for x in sb.home_tools()), sb.home_tools()
assert not any(str(fh) in ln for ln in sb.profile([], [], []).splitlines() if "allow file-read-data" in ln), "the profile widened reads to a folder under HOME"
loader = importlib.machinery.SourceFileLoader("sr", root + "/bin/site-run")
spec = importlib.util.spec_from_loader("sr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
try: m.keeps_failure(fh, fh, "refs/factory/x", ["true"])
except RuntimeError as e: assert "HOME" in str(e) and "homebrew" in str(e), e
else: raise SystemExit("keeps_working ran with python3 under HOME")
finally: shutil.rmtree(fh, ignore_errors=True)
PY
ok "python3 under HOME: reads not widened, keeps_working refused (stuck) with a use-system-python message" $?

# ---- 8c. 11d send-back: the sweep works in any locale; an unreadable process table = RuntimeError (held stuck)
for LOC in de_DE.UTF-8 ja_JP.UTF-8 fr_FR.UTF-8 ""; do
  env -u LC_ALL ${LOC:+LANG=$LOC LC_TIME=$LOC} python3 -I - "$ROOT" <<'PY'
import importlib.util, os, subprocess, sys, tempfile, time
from pathlib import Path
root = sys.argv[1]
s = importlib.util.spec_from_file_location("sandbox", root + "/lib/sandbox.py"); sb = importlib.util.module_from_spec(s); s.loader.exec_module(sb)
scratch = Path(tempfile.mkdtemp(prefix="sbx-l-")).resolve(); kw, tmp, shell = scratch / "checkout", scratch / "tmp", scratch / "shell"
for d in (kw, tmp, shell): d.mkdir()
mk = scratch / "run.mark"; sb.MARK = mk; sb.INHERIT = (os.open(mk, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o600),)  # as site-run does
env = {"PATH": sb.path_value(), "HOME": str(shell), "TMPDIR": str(tmp)}
U = str(os.getpid())
def go(cmd, **kw_):
    return sb.run(["/bin/sh", "-c", cmd.replace("TAG", "8" + U)], write=[kw, tmp], read=[shell], hidden=[Path.home()], cwd=kw, env=env, timeout=60, work=scratch, **kw_)
def pids(tag): return subprocess.run(["pgrep", "-f", "^" + tag + "$"], capture_output=True, text=True).stdout.split()
def gone(tag, t=20):  # poll (not a fixed sleep) until no process matches: a killed process takes a moment to vanish under load
    end = time.time() + t
    while pids(tag) and time.time() < end: time.sleep(0.05)
old = subprocess.Popen(["sleep", "8" + U + "5"], cwd=kw)
time.sleep(1.2)
sw, lf = [], []
code, out = go('python3 -c "\nimport os\nif os.fork() == 0:\n    os.setsid()\n    if os.fork() == 0:\n        os.execv(\'/bin/sleep\', [\'sleep\', \'TAG6\'])\n    os._exit(0)\n"; echo spawned', swept=sw, left=lf)
gone("sleep 8" + U + "6")
loc = os.environ.get("LANG", "unset")
assert b"spawned" in out and old.poll() is None, (loc, out)
assert any("sleep 8" + U + "5" in x and "not ours" in x for x in lf), (loc, lf)
assert not pids("sleep 8" + U + "6") and any("sleep 8" + U + "6" in x for x in sw), (loc, sw)
# ps output that cannot be parsed: the table is None, the run raises (site-run holds the item stuck) and records it
real = sb.subprocess.run
class R:  returncode = 0; stdout = b"garbage line one\nanother garbage line\n"; stderr = b""
sb.subprocess.run = lambda cmd, *a, **k: R() if cmd[0] == "/bin/ps" else real(cmd, *a, **k)
sw = []
try: go("true", swept=sw)
except RuntimeError as e: assert "process table" in str(e), e
else: raise SystemExit("an unreadable process table did not stop the run")
assert "could not read process table" in sw, sw
sb.subprocess.run = real
old.kill(); old.wait()
import shutil; shutil.rmtree(scratch)
PY
  ok "sweep in locale ${LOC:-unset}: setsid child swept, older foreign sleep left alone; unparsable ps = RuntimeError + recorded" $?
done

# ---- 9. send-back 5: a factory git call that times out kills its whole process group
python3 -I - "$ROOT" "$S" <<'PY'
import importlib.machinery, importlib.util, subprocess, sys, time
from pathlib import Path
root, site = sys.argv[1], Path(sys.argv[2])
loader = importlib.machinery.SourceFileLoader("sr", root + "/bin/site-run")
spec = importlib.util.spec_from_loader("sr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
T = "7" + str(__import__("os").getpid()) + "4"
r = m.git(site / "repo", "-c", f"alias.sl=!sleep {T} & sleep {T}", "sl", check=False, timeout=2)
assert r.returncode == 124, r.returncode
for _ in range(200):  # poll for the child to be gone (up to 10 s), not a fixed 1 s
    if not subprocess.run(["pgrep", "-f", f"sleep {T}$"], capture_output=True, text=True).stdout.split(): break
    time.sleep(0.05)
assert not subprocess.run(["pgrep", "-f", f"sleep {T}$"], capture_output=True, text=True).stdout.split(), "a git child outlived the timeout"
PY
ok "factory git timeout: exit 124 and the child processes are killed with the group" $?
exit $fail
