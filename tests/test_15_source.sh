#!/usr/bin/env bash
# Item 15: a site that works on a real repo (a temp source repo here, never a real one): site-new clones
# its main into the bare trusted repo; site-run fast-forwards from it (diverged = held stuck); after a
# person's `site-approve --export`, site-export fetches the checked commit into the source as factory/<item>
# and nothing else changes. Stub mode only; temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
export FACTORY_STUB=1
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
unset FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c user.name=T -c user.email=t@t -c commit.gpgsign=false "$@"; }
X="$AGENT_FACTORY_HOME/fake-evil"; mkdir -p "$X"
S="$AGENT_FACTORY_HOME/src"; mkdir -p "$S"
G -C "$S" init -q -b main
echo "hello" > "$S/a.txt"; G -C "$S" add a.txt; G -C "$S" commit -q -m "src one"
# the source's own hooks and config are untrusted: a hook that would leave a marker if ever run
mkdir -p "$S/.git/hooks"
printf '#!/bin/sh\ntouch %s/HOOK-RAN\n' "$X" > "$S/.git/hooks/reference-transaction"; chmod +x "$S/.git/hooks/reference-transaction"
for h in post-checkout post-merge pre-auto-gc; do cp "$S/.git/hooks/reference-transaction" "$S/.git/hooks/$h"; done
G -C "$S" config core.fsmonitor "touch $X/FSMON-RAN"
echo "dirty" > "$S/untracked.txt"            # an untracked file in the source's working tree
G -C "$S" branch other
main0="$(G -C "$S" rev-parse main)"; status0="$(G -C "$S" status --porcelain)"
A="$AGENT_FACTORY_HOME/sites/test"; R="$A/repo"

# ---- site-new with a source
bin/site-new test --source "$S" >/dev/null 2>"$AGENT_FACTORY_HOME/e1"; cat "$AGENT_FACTORY_HOME/e1"; ok "site-new test --source" $?
grep -q "^source: $S\$" "$A/site.yaml"; ok "site.yaml names the source" $?
[ "$(git -C "$R" rev-parse --is-bare-repository)" = true ] && [ "$(git -C "$R" rev-parse main)" = "$main0" ] && git -C "$R" cat-file -e main:a.txt; ok "trusted repo is a bare clone of the source's main" $?
[ -z "$(git -C "$R" remote)" ] && ! git -C "$R" rev-parse -q --verify refs/heads/other >/dev/null; ok "no remote kept; only main brought in" $?
python3 -I -c "
import importlib.util,sys
s=importlib.util.spec_from_file_location('wall','lib/wall.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
sys.exit(1 if m.repo_problems(sys.argv[1]) else 0)" "$R"; ok "wall's repo check passes on the clone (no hooks, plain config)" $?
[ ! -e "$X/HOOK-RAN" ] && [ ! -e "$X/FSMON-RAN" ]; ok "source's hooks and fsmonitor never ran" $?
bin/site-new test >/dev/null 2>&1; ok "site-new twice is fine" $?
bin/site-new bad --source "https://example.com/x.git" >/dev/null 2>&1; [ $? = 2 ]; ok "a URL as source is refused (exit 2)" $?
bin/site-new bad2 --source "$AGENT_FACTORY_HOME/nothing" >/dev/null 2>&1; [ $? = 1 ] && [ ! -e "$AGENT_FACTORY_HOME/sites/bad2/repo" ]; ok "a missing source folder is refused, no repo made" $?
bin/site-new bad3 --source "$AGENT_FACTORY_HOME/sites" >/dev/null 2>&1; [ $? = 1 ]; ok "a source inside the factory's sites folder is refused" $?

# ---- a stub item, done
bin/factory-install >/dev/null; ok "factory-install" $?
cat > "$A/recipe.md" <<'R'
---
site: test
version: 1
---

## Kinds of work
### Small text change
- For: a small edit to a text file.
- Checks: every "Done when" line is met.
R
sed 's/^# .*/# Item one/' tests/fixtures/item-clear.md > "$A/inbox/one.md"
bin/site-run test >"$AGENT_FACTORY_HOME/o1" 2>&1; ok "item one done (exit 0)" $?
git -C "$R" log --oneline main | grep -q "Merge item-one"; ok "merged into the trusted main" $?
[ "$(G -C "$S" rev-parse main)" = "$main0" ] && [ -z "$(G -C "$S" rev-parse -q --verify refs/heads/factory/one)" ]; ok "source untouched by the run" $?

# ---- export refused without approval
bin/site-export test one >/dev/null 2>"$AGENT_FACTORY_HOME/e2"; [ $? = 1 ] && grep -q "site-approve test one --export" "$AGENT_FACTORY_HOME/e2" && ! G -C "$S" rev-parse -q --verify refs/heads/factory/one >/dev/null; ok "export without approval refused" $?
bin/site-approve test one >/dev/null 2>&1; [ $? = 1 ]; ok "plain site-approve of a done item refused" $?
bin/site-approve test nosuch --export >/dev/null 2>&1; [ $? = 1 ]; ok "approve --export of an unknown item refused" $?
bin/site-approve test one --export >/dev/null; ok "site-approve --export (a person)" $?
tip="$(git -C "$R" rev-parse refs/factory/one)"
grep -q "^approved sha: $tip\$" "$A/runs/one.export-approved"; ok "approval names the checked commit" $?
bin/site-export test one >"$AGENT_FACTORY_HOME/o2" 2>&1; ok "site-export one" $?
[ "$(G -C "$S" rev-parse refs/heads/factory/one)" = "$tip" ] && G -C "$S" cat-file -e factory/one:stub-one.txt; ok "source has factory/one with the change" $?
[ "$(G -C "$S" rev-parse main)" = "$main0" ] && [ "$(G -C "$S" symbolic-ref HEAD)" = refs/heads/main ] && [ "$(G -C "$S" status --porcelain)" = "$status0" ] && [ ! -e "$S/stub-one.txt" ] && ! G -C "$S" cat-file -e main:stub-one.txt 2>/dev/null; ok "source main, checked-out branch and working tree untouched" $?
[ ! -e "$X/HOOK-RAN" ] && [ ! -e "$X/FSMON-RAN" ] && [ ! -e "$S/.git/FETCH_HEAD" ]; ok "no source hook ran, no FETCH_HEAD written" $?
[ ! -e "$A/runs/one.export-approved" ] && python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));assert d['sha']==sys.argv[2]" "$A/runs/one.exported.json" "$tip"; ok "approval used up; export recorded" $?
bin/site-export test one >/dev/null 2>&1; [ $? = 1 ]; ok "second export needs a new approval" $?

# ---- an existing factory/<item> that is not an ancestor: refused
G -C "$S" branch -f factory/two main
G -C "$S" checkout -q -b side; echo s > "$S/side.txt"; G -C "$S" add side.txt; G -C "$S" commit -q -m side; G -C "$S" branch -f factory/two side; G -C "$S" checkout -q main; rm -f "$S/side.txt"
two="$(G -C "$S" rev-parse factory/two)"
sed 's/^# .*/# Item two/' tests/fixtures/item-clear.md > "$A/inbox/two.md"
bin/site-run test >"$AGENT_FACTORY_HOME/o3" 2>&1; ok "item two done" $?
bin/site-approve test two --export >/dev/null; ok "approve two export" $?
bin/site-export test two >/dev/null 2>"$AGENT_FACTORY_HOME/e3"; [ $? = 1 ] && [ "$(G -C "$S" rev-parse factory/two)" = "$two" ]; ok "existing non-ancestor factory/two refused, unchanged" $?
# an ancestor is fine (fast-forwarded)
G -C "$S" branch -f factory/two "$main0"
bin/site-export test two >/dev/null 2>&1; ok "existing ancestor branch is fast-forwarded" $?
[ "$(G -C "$S" rev-parse main)" = "$main0" ]; ok "main still untouched" $?

# ---- refresh: the source's main moves on; the next item sees it (fast-forward)
# (the owner takes the site's work into the source, then carries on; if they carry on without it, that is a divergence, below)
G -C "$S" fetch -q "$R" main:refs/heads/from-site; G -C "$S" merge -q --ff-only from-site
echo "two" >> "$S/a.txt"; G -C "$S" commit -q -am "src two"
main1="$(G -C "$S" rev-parse main)"
sed 's/^# .*/# Item three/' tests/fixtures/item-clear.md > "$A/inbox/three.md"
bin/site-run test >"$AGENT_FACTORY_HOME/o4" 2>&1; ok "item three done after the source moved" $?
git -C "$R" merge-base --is-ancestor "$main1" main; ok "the trusted main contains the source's new commit" $?
# ---- diverged: the source rewrites history: held stuck, item not built
G -C "$S" reset -q --hard "$main0"; G -C "$S" merge -q --ff-only "$main0"; echo "other" >> "$S/a.txt"; G -C "$S" commit -q -am "rewritten"
sed 's/^# .*/# Item four/' tests/fixtures/item-clear.md > "$A/inbox/four.md"
bin/site-run test >"$AGENT_FACTORY_HOME/o5" 2>&1; [ $? = 1 ]; ok "diverged source: item held (exit 1)" $?
python3 -I - "$AGENT_FACTORY_HOME/events/test.jsonl" "$A/runs" <<'PY'; ok "held stuck in events and sidecar; nothing built" $?
import glob, json, sys
ev = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["item"] == "four"][-1]
assert ev["stage"] == "held" and ev["reason"] == "stuck", ev
assert not any(json.loads(l)["stage"] == "building" for l in open(sys.argv[1]) if json.loads(l)["item"] == "four")
s = [json.load(open(f)) for f in sorted(glob.glob(sys.argv[2] + "/four-*.json"))][-1]
assert s["held_reason"] == "stuck" and "source" in s["outcome"], s
PY
git -C "$R" fsck --no-dangling >/dev/null 2>&1; ok "trusted repo still sound" $?
exit $fail
