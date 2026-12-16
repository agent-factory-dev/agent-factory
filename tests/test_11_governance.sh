#!/usr/bin/env bash
# Item 11: ref guard, approval levels, site-approve, budget, keeps_working, site-check-wall on bad settings.
# Stub mode only (the stub builder can be told to also commit on main); temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
export FACTORY_STUB=1
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
unset FACTORY_STUB_CHECKER FACTORY_HOST_LOGIN
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
bin/site-new test >/dev/null; ok "site-new test" $?
bin/factory-install >/dev/null; ok "factory-install" $?
S="$AGENT_FACTORY_HOME/sites/test"; EV="$AGENT_FACTORY_HOME/events/test.jsonl"; R="$S/runs"; REPO="$S/repo"
mkdir -p "$(dirname "$EV")"
cp "$S/recipe.md" "$AGENT_FACTORY_HOME/recipe.good"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; [ -z "${2:-}" ] || printf '\n%s\n' "$2" >> "$S/inbox/$1.md"; }
fresh() { cp "$AGENT_FACTORY_HOME/recipe.good" "$S/recipe.md"; : > "$EV"; rm -f "$R"/*.md; }
edit() { python3 -I - "$S/recipe.md" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1:]
t = open(p).read(); assert old in t, old
open(p, "w").write(t.replace(old, new, 1))
PY
}
# last event of an item: its stage and reason
held_reason() { python3 -I -c "
import json,sys
ev=[json.loads(l) for l in open('$EV') if json.loads(l)['item']=='$1']
print(ev[-1]['stage'], ev[-1].get('reason',''))"; }
stages() { python3 -I -c "
import json
print(' '.join(json.loads(l)['stage'] for l in open('$EV') if json.loads(l)['item']=='$1'))"; }
rec() { ls "$R/$1"-2*.md | tail -1; }

# ---- 1. ref guard: the builder also commits on main -> held stuck, record lists the ref
fresh; item refs "stub-builder: commit-main"
bin/site-run test "$S/inbox/refs.md" >"$AGENT_FACTORY_HOME/o1" 2>&1; [ $? = 1 ]; ok "ref change: exit 1" $?
[ "$(held_reason refs)" = "held stuck" ]; ok "ref change: held event reason stuck" $?
grep -q "^- held reason: stuck" "$(rec refs)" && grep -q "^- changed refs: refs/heads/main" "$(rec refs)"; ok "ref change: record has reason stuck and lists refs/heads/main" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-refs"; ok "ref change: nothing merged" $?
[ "$(git -C "$REPO" rev-parse --abbrev-ref HEAD)" = main ]; ok "ref change: repo left on main" $?
! grep -q '"stage": "checking-work"' <(grep '"item": "refs"' "$EV"); ok "ref change: checker never ran" $?

# ---- 2. amber (core default): merge done, told in the record and the summary
fresh; item amber
bin/site-run test "$S/inbox/amber.md" >"$AGENT_FACTORY_HOME/o2" 2>&1; [ $? = 0 ]; ok "amber merge: exit 0" $?
grep -q "^Told Eoin: merged item-amber" "$AGENT_FACTORY_HOME/o2"; ok "amber: summary tells Eoin" $?
sed -n '/^## Told Eoin/,/^## Outcome/p' "$(rec amber)" | grep -q "merged item-amber into main"; ok "amber: record 'Told Eoin' section" $?
[ "$(held_reason amber)" = "done " ]; ok "amber: done" $?

# ---- 3. red merge: held needs-approval -> site-approve -> site-run goes straight to finish
fresh; edit "  merge: amber" "  merge: red"; item gated
bin/site-run test "$S/inbox/gated.md" >"$AGENT_FACTORY_HOME/o3" 2>&1; [ $? = 1 ]; ok "red merge: exit 1 (held)" $?
[ "$(held_reason gated)" = "held needs-approval" ]; ok "red merge: held event reason needs-approval" $?
grep -q "^- held reason: needs-approval" "$(rec gated)" && grep -q "merge (red)" "$(rec gated)" && grep -q "site-approve test gated" "$(rec gated)"; ok "red merge: record names the action, reason and clear command" $?
grep -q "site-approve test gated" "$AGENT_FACTORY_HOME/o3"; ok "red merge: output prints the clear command" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-gated"; ok "red merge: not merged yet" $?
bin/site-run test gated >/dev/null 2>&1; [ $? = 2 ]; ok "site-run <item> without approval: refused (exit 2)" $?
bin/site-approve test nosuch >/dev/null 2>&1; [ $? = 1 ]; ok "site-approve refuses an item that is not held" $?
n=$(grep -c . "$EV")
bin/site-approve test gated >/dev/null; [ $? = 0 ] && [ -f "$R/gated.approved" ]; ok "site-approve writes runs/gated.approved" $?
bin/site-run test gated >"$AGENT_FACTORY_HOME/o3b" 2>&1; rc=$?; [ $rc = 0 ] || cat "$AGENT_FACTORY_HOME/o3b"; [ $rc = 0 ]; ok "approved: site-run <item> finishes (exit 0)" $?
git -C "$REPO" log --oneline main | grep -q "Merge item-gated"; ok "approved: merged into main" $?
[ "$(held_reason gated)" = "done " ] && [ "$(grep -c '"stage": "building"' "$EV")" = 2 ]; ok "approved: done, no second build" $?
[ ! -f "$R/gated.approved" ]; ok "approved: marker consumed" $?
grep -q "^- resumed: yes" "$(rec gated)" && grep -q "^- recipe sha256: [0-9a-f]\{64\}" "$(rec gated)"; ok "approved: record says resumed, has recipe sha256" $?
# an approval does not cover a branch that changed afterwards
fresh; edit "  merge: amber" "  merge: red"; item tamper
bin/site-run test "$S/inbox/tamper.md" >/dev/null 2>&1
bin/site-approve test tamper >/dev/null
( cd "$REPO" && git checkout -q item-tamper && echo x > sneaky.txt && git add sneaky.txt && git -c user.name=a -c user.email=a@b commit -q -m sneaky && git checkout -q main )
bin/site-run test tamper >/dev/null 2>&1; [ $? = 2 ]; ok "branch changed after approval: refused (exit 2)" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-tamper"; ok "branch changed after approval: not merged" $?

# ---- 4. budget: items_per_day 1 -> the second item is held over-budget, no building
rm -f "$R"/*.md; fresh; edit "items_per_day: 5" "items_per_day: 1"; item first; sleep 1; item second
bin/site-run test "$S/inbox/first.md" >/dev/null 2>&1; [ $? = 0 ]; ok "budget 1: first item done" $?
bin/site-run test "$S/inbox/second.md" >"$AGENT_FACTORY_HOME/o4" 2>&1; [ $? = 1 ]; ok "budget 1: second item exit 1" $?
[ "$(held_reason second)" = "held over-budget" ] && [ "$(stages second)" = "queued held" ]; ok "budget 1: held over-budget, no check or build" $?
grep -q "^- held reason: over-budget" "$(rec second)"; ok "budget 1: record has the reason" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-second"; ok "budget 1: not merged" $?

# ---- 5. keeps_working: failing -> send-back naming the command; passing -> done
fresh; edit "  - git status --short" "  - test -f never-there.txt"; item kwfail "stub-checker: pass"
bin/site-run test "$S/inbox/kwfail.md" >/dev/null 2>&1; [ $? = 1 ]; ok "failing keeps_working: not done (exit 1)" $?
python3 -I - "$EV" <<'PY'
import json, sys
ev = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["item"] == "kwfail"]
sb = [e for e in ev if e["stage"] == "sent-back"]
assert sb and all("keeps_working failed" in e["reason"] and "never-there.txt" in e["reason"] for e in sb), sb
assert ev[-1]["stage"] == "held" and ev[-1]["reason"] == "sent-back-limit", ev[-1]
PY
ok "failing keeps_working: send-back names the command; held sent-back-limit" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-kwfail"; ok "failing keeps_working: not merged" $?
fresh; edit "  - git status --short" "  - test -f stub-kwpass.txt"; item kwpass
bin/site-run test "$S/inbox/kwpass.md" >/dev/null 2>&1; [ $? = 0 ]; ok "passing keeps_working: done" $?
! grep -q "sent-back" "$EV"; ok "passing keeps_working: no send-back" $?

# ---- 6. keeps_working runs with a clean env: a token the caller has set prints nothing
fresh; edit "  - git status --short" '  - printf "tok=[%s] home=%s\n" "$GITHUB_TOKEN" "$HOME"; false'; item kwenv "stub-checker: pass"
GITHUB_TOKEN=sekret-token-123 bin/site-run test "$S/inbox/kwenv.md" >"$AGENT_FACTORY_HOME/o6" 2>&1
grep -q "tok=\[\] home=$S/shell" "$EV"; ok "keeps_working env: token empty, HOME is the site shell" $?
! grep -rq "sekret-token-123" "$EV" "$R" "$AGENT_FACTORY_HOME/o6"; ok "keeps_working env: the token appears nowhere" $?

# ---- 7. site-check-wall on an unreadable settings.json: no traceback, an OPEN row naming the file
fresh; cp "$S/config/settings.json" "$AGENT_FACTORY_HOME/settings.good"
printf '{bad' > "$S/config/settings.json"
out="$(bin/site-check-wall --static test 2>&1)"; rc=$?
[ $rc = 1 ] && ! printf '%s' "$out" | grep -q Traceback && printf '%s' "$out" | grep -q "OPEN.*$S/config/settings.json"; ok "bad settings.json: OPEN row naming the file, no traceback, exit 1" $?
item badwall; bin/site-run test "$S/inbox/badwall.md" >/dev/null 2>&1; [ $? = 2 ] && [ -f "$S/inbox/badwall.md" ]; ok "bad settings.json: site-run refuses, item stays in inbox/" $?
printf '\xff[]' > "$S/config/settings.json"
out="$(bin/site-check-wall --static test 2>&1)"; [ $? = 1 ] && ! printf '%s' "$out" | grep -q Traceback; ok "non-UTF-8 settings.json: no traceback" $?
cp "$AGENT_FACTORY_HOME/settings.good" "$S/config/settings.json"

# ---- 8. git hooks / config the builder writes never run; the item is held stuck
fresh; item hooky "stub-builder: hooks"
bin/site-run test "$S/inbox/hooky.md" >"$AGENT_FACTORY_HOME/o8" 2>&1; [ $? = 1 ]; ok "builder writes hook + fsmonitor config: exit 1" $?
[ "$(held_reason hooky)" = "held stuck" ] && grep -q "^- held reason: stuck" "$(rec hooky)"; ok "hooks/config changed: held stuck (event and record)" $?
[ ! -e "$S/post-merge-ran" ] && [ ! -e "$S/fsm-ran" ]; ok "neither the post-merge hook nor the fsmonitor script ran" $?
! git -C "$REPO" log --oneline main | grep -q "Merge item-hooky"; ok "hooks/config changed: nothing merged" $?
rm -f "$REPO/.git/hooks/post-merge" "$REPO/.git/hooks/fsm"; git -C "$REPO" config --unset core.fsmonitor; git -C "$REPO" checkout -q -f main

# ---- 9. keeps_working is sandboxed (no network, no reads of the factory home or the installer's HOME, no writes but the repo and a temp dir)
python3 -I -c "
import socket,sys,time
s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); open(sys.argv[1],'w').write(str(s.getsockname()[1])); time.sleep(120)" "$AGENT_FACTORY_HOME/port" &
LPID=$!; for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$AGENT_FACTORY_HOME/port" ] && break; sleep 0.3; done
PORT=$(cat "$AGENT_FACTORY_HOME/port")
python3 -I -c "import socket; socket.create_connection(('127.0.0.1', $PORT), 2)"; ok "control: the test's own shell can reach the listener" $?
echo ok > "$REPO/v"
fresh; edit "  - git status --short" "  - git status --short
  - ls . >/dev/null
  - test \"\$(cat v)\" = \"ok\"
  - echo hi > \"\$TMPDIR/probe\"
  - ! ls \"$HOME\" >/dev/null 2>&1
  - ! cat $S/config/settings.json >/dev/null 2>&1
  - ! echo x > $S/runs/x
  - ! echo x > .git/hooks/evil
  - ! git tag t1
  - ! python3 -c \"import socket; socket.create_connection(('127.0.0.1', $PORT), 2)\" 2>/dev/null"
item sand
bin/site-run test "$S/inbox/sand.md" >"$AGENT_FACTORY_HOME/o9" 2>&1; rc=$?; [ $rc = 0 ] || cat "$AGENT_FACTORY_HOME/o9"; [ $rc = 0 ]; ok "sandboxed keeps_working: every escape fails, every control passes (done)" $?
[ ! -e "$S/runs/x" ] && [ ! -e "$REPO/.git/hooks/evil" ] && [ -z "$(git -C "$REPO" tag -l)" ]; ok "sandboxed keeps_working: nothing was written outside" $?
rm -f "$REPO/v"
fresh; edit "  - git status --short" '  - sh -c "exit 1"'; item kwq "stub-checker: pass"
bin/site-run test "$S/inbox/kwq.md" >/dev/null 2>&1
grep '"stage": "sent-back"' "$EV" | head -1 | grep -qF 'sh -c \"exit 1\"'; ok "quote inside a command is kept (send-back names sh -c \"exit 1\")" $?
python3 -I - "$ROOT" <<'PY2'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("o", sys.argv[1] + "/core/ontology.py")
o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
got = o.parse('k:\n  - test "$(cat v)" = "ok"\n  - sh -c "exit 1"\n  - "quoted"\n  - \'it\'\'s\'\nm: "x"\n')
assert got["k"] == ['test "$(cat v)" = "ok"', 'sh -c "exit 1"', "quoted", "it''s"], got
assert got["m"] == "x"
PY2
ok "YAML reader strips one matching outer pair only" $?
kill $LPID 2>/dev/null

# ---- 10. budget fails closed on a record it cannot understand
fresh; rm -f "$R"/*.md; printf '# Run: broken\n\nno start time here\n' > "$R/broken-20261216T000000000000Z.md"; item bud
bin/site-run test "$S/inbox/bud.md" >/dev/null 2>&1; [ $? = 1 ] && [ "$(held_reason bud)" = "held over-budget" ] && [ "$(stages bud)" = "queued held" ]; ok "unparsable record: held over-budget, not counted as 0" $?
rm -f "$R/broken-"*.md

# ---- 11. python-level checks: timeouts, process groups, missing sandbox, verify(), record names
cp -R "$REPO" "$AGENT_FACTORY_HOME/repo2"
python3 -I - "$ROOT" "$S" "$AGENT_FACTORY_HOME" <<'PY2'
import importlib.machinery, importlib.util, os, subprocess, sys, time
from pathlib import Path
root, site, fh = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
loader = importlib.machinery.SourceFileLoader("sr", root + "/bin/site-run")
spec = importlib.util.spec_from_loader("sr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
repo, shell = site / "repo", site / "shell"
def alive(pid):
    try: os.kill(pid, 0); return True
    except ProcessLookupError: return False
# a command that times out: reported, and its grandchild is killed with it
out = m.keeps_failure(repo, shell, ["sleep 600 & echo $! > pidfile; sleep 600"], timeout=3)
pid = int((repo / "pidfile").read_text()); (repo / "pidfile").unlink()
time.sleep(0.5)
assert "timed out" in out and "sleep 600" in out, out
assert not alive(pid), "grandchild survived the timeout"
# a command that exits 0 but leaves a background child: the child is killed too
assert m.keeps_failure(repo, shell, ["sleep 600 & echo $! > pidfile"], timeout=20) == ""
pid = int((repo / "pidfile").read_text()); (repo / "pidfile").unlink(); time.sleep(0.5)
assert not alive(pid), "background child outlived the command"
# the last 20 lines, and the exit code
out = m.keeps_failure(repo, shell, ["seq 1 50; exit 3"])
assert "exit 3" in out and "\n50" in out and "\n31" in out and "\n30\n" not in out, out
# no sandbox: refuse, never run unsandboxed
m.SANDBOX_EXEC = "/nonexistent/sandbox-exec"
try: m.keeps_failure(repo, shell, ["true"]); raise SystemExit("ran without a sandbox")
except RuntimeError: pass
m.SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# verify(): each change after the snapshot is refused
r2 = fh / "repo2"
subprocess.run(["git", "-C", str(r2), "branch", "item-x"], check=True)
def fresh_run():
    run = m.Run("test", site, "x"); run.refs0 = m.refs_of(r2); run.integrity0 = m.integrity(r2)
    run.passed_sha = m.git(r2, "rev-parse", "refs/heads/item-x").stdout.strip(); return run
def refuses(label, run):
    try: m.verify(run, r2, "item-x")
    except RuntimeError: return
    raise SystemExit("verify accepted: " + label)
m.verify(fresh_run(), r2, "item-x")
run = fresh_run(); subprocess.run(["git", "-C", str(r2), "tag", "sneaky"], check=True); refuses("a new tag", run)
subprocess.run(["git", "-C", str(r2), "tag", "-d", "sneaky"], check=True, capture_output=True)
run = fresh_run(); run.passed_sha = "0" * 40; refuses("a tip that is not the passed sha", run)
run = fresh_run(); (r2 / ".git" / "hooks" / "post-commit").write_text("#!/bin/sh\n"); refuses("a new hook", run)
(r2 / ".git" / "hooks" / "post-commit").unlink()
run = fresh_run(); (r2 / ".git" / "info" / "attributes").write_text("* filter=x\n"); refuses("info/attributes", run)
(r2 / ".git" / "info" / "attributes").unlink()
run = fresh_run(); subprocess.run(["git", "-C", str(r2), "config", "diff.external", "x"], check=True); refuses("config", run)
run = fresh_run()
subprocess.run(["git", "-C", str(r2), "commit", "-q", "--allow-empty", "-m", "moved", "--no-verify"], check=True,
               env={**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"})
refuses("main moved", run)
# record names never collide, and the newest is found by time then run number
a = m.Run("test", site, "dup"); b = m.Run("test", site, "dup"); b.start = a.start
a.outcome, b.outcome = "first one", "second one"
pa, pb = a.write(), b.write()
assert pa != pb and pa.exists() and pb.exists() and "first one" in pa.read_text() and "second one" in pb.read_text()
path, text = m.records.latest(site / "runs", "dup")
assert path == pb and "second one" in text, path
pa.unlink(); pb.unlink()
PY2
ok "keeps_working timeouts/process groups/no sandbox, verify(), record names" $?
exit $fail
