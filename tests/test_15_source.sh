#!/usr/bin/env bash
# Item 15: a site that works on a real repo (a temp source repo here, never a real one): site-new clones
# its main into the bare trusted repo; site-run fast-forwards from it (rewritten = held stuck); finish is
# `export`: after PASS the item waits for site-approve, then site-run fetches the checked commit into the
# source as factory/<item> and nothing else changes. The trusted main is never merged into locally, so the
# loop (export, owner merges, next item) keeps working. Stub mode only; temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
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
OUT="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-src.XXXXXX")" && pwd -P)"; trap 'rm -rf "${AGENT_FACTORY_HOME:?}" "${OUT:?}"' EXIT  # a source may not sit in the factory home
S="$OUT/src"; mkdir -p "$S"
. tests/site-file.sh
SF_FM() { printf -- '---\nsite: test\nversion: 1\nsettings:\n  finish: %s\n---\n\n## Kinds of work\n### Small text change\n- For: a small edit to a text file.\n- Checks: every "Done when" line is met.\n' "$1"; }
G -C "$S" init -q -b main
echo "hello" > "$S/a.txt"; SF_FM export > "$S/factory.md"; G -C "$S" add a.txt factory.md; G -C "$S" commit -q -m "src one"  # the site file is committed in the source's main
# the source's own hooks and config are untrusted: a hook that would leave a marker if ever run
mkdir -p "$S/.git/hooks"
printf '#!/bin/sh\ntouch %s/HOOK-RAN\n' "$X" > "$S/.git/hooks/reference-transaction"; chmod +x "$S/.git/hooks/reference-transaction"
for h in post-checkout post-merge pre-auto-gc; do cp "$S/.git/hooks/reference-transaction" "$S/.git/hooks/$h"; done
G -C "$S" config core.fsmonitor "touch $X/FSMON-RAN"
echo "dirty" > "$S/untracked.txt"            # an untracked file in the source's working tree
G -C "$S" branch other
main0="$(G -C "$S" rev-parse main)"; status0="$(G -C "$S" status --porcelain)"
AR="$AGENT_FACTORY_HOME/areas/test"; mkdir -p "$AR"; A="$AR/.factory"; R="$A/repo"  # AR: the area; A: its state folder

# ---- site-new with a source
bin/site-new "$AR" --source "$S" >/dev/null 2>"$AGENT_FACTORY_HOME/e1"; cat "$AGENT_FACTORY_HOME/e1"; ok "site-new <area> --source" $?
approve_new "$AR"; [ "$(cat "$A/source")" = "$S" ] && git -C "$R" cat-file blob main:factory.md | grep -q "^  finish: export\$"; ok ".factory/source names the source; the committed factory.md says finish: export" $?
[ "$(git -C "$R" rev-parse --is-bare-repository)" = true ] && [ "$(git -C "$R" rev-parse main)" = "$main0" ] && git -C "$R" cat-file -e main:a.txt; ok "trusted repo is a bare clone of the source's main" $?
[ -z "$(git -C "$R" remote)" ] && ! git -C "$R" rev-parse -q --verify refs/heads/other >/dev/null; ok "no remote kept; only main brought in" $?
python3 -I -c "
import importlib.util,sys
s=importlib.util.spec_from_file_location('wall','lib/wall.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
sys.exit(1 if m.repo_problems(sys.argv[1]) else 0)" "$R"; ok "wall's repo check passes on the clone (no hooks, plain config)" $?
[ ! -e "$X/HOOK-RAN" ] && [ ! -e "$X/FSMON-RAN" ]; ok "source's hooks and fsmonitor never ran" $?
bin/site-new "$AR" >/dev/null 2>&1; ok "site-new twice is fine" $?
mkdir -p "$AGENT_FACTORY_HOME/areas/bad"; bin/site-new "$AGENT_FACTORY_HOME/areas/bad" --source "https://example.com/x.git" >/dev/null 2>&1; [ $? = 2 ]; ok "a URL as source is refused (exit 2)" $?
mkdir -p "$AGENT_FACTORY_HOME/areas/bad2"; bin/site-new "$AGENT_FACTORY_HOME/areas/bad2" --source "$AGENT_FACTORY_HOME/nothing" >/dev/null 2>&1; [ $? = 1 ] && [ ! -e "$AGENT_FACTORY_HOME/areas/bad2/.factory/repo" ]; ok "a missing source folder is refused, no repo made" $?
G -C "$S" worktree add -q "$OUT/wt" other >/dev/null 2>&1; mkdir -p "$AGENT_FACTORY_HOME/areas/bad4"; bin/site-new "$AGENT_FACTORY_HOME/areas/bad4" --source "$OUT/wt" >/dev/null 2>"$AGENT_FACTORY_HOME/e4"; [ $? = 1 ] && grep -q "git worktree" "$AGENT_FACTORY_HOME/e4" && [ ! -e "$AGENT_FACTORY_HOME/areas/bad4/.factory/repo" ]; ok "a source that is a git worktree (.git is a file) is refused" $?
G clone -q --shared "$S" "$OUT/alt"; mkdir -p "$AGENT_FACTORY_HOME/areas/bad5"; bin/site-new "$AGENT_FACTORY_HOME/areas/bad5" --source "$OUT/alt" >/dev/null 2>"$AGENT_FACTORY_HOME/e5"; [ $? = 1 ] && grep -q "alternates" "$AGENT_FACTORY_HOME/e5"; ok "a source with alternates (clone --shared) is refused" $?
mkdir -p "$AGENT_FACTORY_HOME/areas/bad3"; bin/site-new "$AGENT_FACTORY_HOME/areas/bad3" --source "$AGENT_FACTORY_HOME" >/dev/null 2>&1; [ $? = 1 ]; ok "a source inside (or holding) the factory home is refused" $?

# ---- config consistency: source needs finish: export, and the reverse (the settings come from the committed factory.md)
S2="$OUT/src2"; mkdir -p "$S2"; G -C "$S2" init -q -b main; echo x > "$S2/a.txt"; SF_FM local-merge > "$S2/factory.md"; G -C "$S2" add a.txt factory.md; G -C "$S2" commit -q -m two
C1="$AGENT_FACTORY_HOME/areas/c1"; mkdir -p "$C1"; bin/site-new "$C1" --source "$S2" >/dev/null 2>&1; approve_new "$C1"
python3 -I bin/factory-config "$C1" source >/dev/null 2>&1; [ $? = 2 ]; ok "a source with local-merge is refused (factory-config)" $?
C2="$AGENT_FACTORY_HOME/areas/c2"; mkdir -p "$C2"; printf '# c2\n' > "$C2/README.md"; bin/site-new "$C2" >/dev/null 2>&1; SF_FM export | sed 's/site: test/site: c2/' > "$AGENT_FACTORY_HOME/c2.md"; put_site_file "$C2" "$AGENT_FACTORY_HOME/c2.md"
python3 -I bin/factory-config "$C2" source >/dev/null 2>&1; [ $? = 2 ]; ok "export without a source is refused (factory-config)" $?
bin/recipe-check "$C2" 2>&1 | grep -q "needs a source"; ok "recipe-check says so too" $?
rm -rf "$C1" "$C2" "$AGENT_FACTORY_HOME/c2.md"
[ -f finish/export/README.md ]; ok "finish/export/README.md exists" $?
[ ! -e bin/site-export ]; ok "no separate site-export script" $?

bin/factory-install >/dev/null; ok "factory-install" $?
last_event() { python3 -I -c "
import json,sys
e=[json.loads(l) for l in open(sys.argv[1]) if json.loads(l)['item']==sys.argv[2]][-1]
print(e['stage'], e.get('reason',''))" "$AGENT_FACTORY_HOME/events/$(cat "$AR/.factory/id").jsonl" "$1"; }

# ---- loop, turn 1: item one passes, waits, is approved, is exported
sed 's/^# .*/# Item one/' tests/fixtures/item-clear.md > "$A/inbox/one.md"
bin/site-run "$AR" >"$AGENT_FACTORY_HOME/o1" 2>&1; [ $? = 1 ]; ok "item one: PASS then held (exit 1)" $?
[ "$(last_event one)" = "held needs-approval" ]; ok "held needs-approval (export is red)" $?
tip="$(git -C "$R" rev-parse refs/factory/one)"
python3 -I - "$A/items/one/runs" "$tip" <<'PY'; ok "sidecar: needs-approval, passed sha, finish export" $?
import glob, json, sys
s = json.load(open(sorted(glob.glob(sys.argv[1] + "/one-2*.json"))[-1]))
assert s["held_reason"] == "needs-approval" and s["passed_sha"] == sys.argv[2] and s["finish"] == "export", s
PY
[ "$(G -C "$S" rev-parse main)" = "$main0" ] && ! G -C "$S" rev-parse -q --verify refs/heads/factory/one >/dev/null && [ "$(git -C "$R" rev-parse main)" = "$main0" ]; ok "nothing exported before approval; trusted main not merged into" $?
bin/site-run "$AR" one >/dev/null 2>&1; [ $? != 0 ]; ok "site-run <item> without approval does not export" $?
! G -C "$S" rev-parse -q --verify refs/heads/factory/one >/dev/null; ok "... still no factory/one in the source" $?
bin/site-approve "$AR" nosuch >/dev/null 2>&1; [ $? = 1 ]; ok "approve of an unknown item refused" $?
bin/site-approve "$AR" one >/dev/null; ok "site-approve (a person)" $?
bin/site-run "$AR" one >"$AGENT_FACTORY_HOME/o2" 2>&1; ok "site-run <item> resumes and exports (exit 0)" $?
[ "$(G -C "$S" rev-parse refs/heads/factory/one)" = "$tip" ] && G -C "$S" cat-file -e factory/one:stub-one.txt && [ "$(G -C "$S" rev-parse factory/one~1)" = "$main0" ]; ok "source has factory/one at the passed sha, based on its main" $?
[ "$(G -C "$S" rev-parse main)" = "$main0" ] && [ "$(G -C "$S" symbolic-ref HEAD)" = refs/heads/main ] && [ "$(G -C "$S" status --porcelain)" = "$status0" ] && [ ! -e "$S/stub-one.txt" ]; ok "source main, checked-out branch and working tree untouched" $?
[ ! -e "$X/HOOK-RAN" ] && [ ! -e "$X/FSMON-RAN" ] && [ ! -e "$S/.git/FETCH_HEAD" ]; ok "no source hook ran, no FETCH_HEAD written" $?
[ ! -e "$A/items/one/approved" ] && ls "$A/items/one/"approved-used-* >/dev/null && [ "$(last_event one)" = "done " ]; ok "approval used up (kept as approved-used-<time>); event done" $?
python3 -I - "$A/items/one/runs" "$tip" <<'PY'; ok "sidecar of the resume: done, exported sha" $?
import glob, json, sys
s = json.load(open(sorted(glob.glob(sys.argv[1] + "/one-2*.json"))[-1]))
assert s["outcome_kind"] == "done" and s["resumed"] and s["exported"].endswith(" factory/one " + sys.argv[2]), s
PY
[ -z "$(git -C "$R" log --oneline main | grep Merge)" ]; ok "trusted main has no merge commit" $?

# ---- loop, turn 2: the owner merges factory/one into the source main (a merge commit); item two builds on top
G -C "$S" merge -q --no-ff -m "owner merges factory/one" factory/one
main1="$(G -C "$S" rev-parse main)"
sed 's/^# .*/# Item two/' tests/fixtures/item-clear.md > "$A/inbox/two.md"
bin/site-run "$AR" >"$AGENT_FACTORY_HOME/o3" 2>&1; [ $? = 1 ]; ok "item two: PASS then held (the refresh fast-forwarded cleanly)" $?
[ "$(git -C "$R" rev-parse main)" = "$main1" ]; ok "trusted main followed the source (fast-forward)" $?
tip2="$(git -C "$R" rev-parse refs/factory/two)"
bin/site-approve "$AR" two >/dev/null && bin/site-run "$AR" two >"$AGENT_FACTORY_HOME/o4" 2>&1; ok "item two approved and exported" $?
[ "$(G -C "$S" rev-parse factory/two)" = "$tip2" ] && [ "$(G -C "$S" rev-parse factory/two~1)" = "$main1" ] && G -C "$S" cat-file -e factory/two:stub-one.txt && G -C "$S" cat-file -e factory/two:stub-two.txt; ok "factory/two is on top of the owner's merge and item one's change" $?
[ "$(G -C "$S" rev-parse main)" = "$main1" ]; ok "source main untouched by the second export" $?

# ---- an existing factory/<item> that is not an ancestor: refused (held stuck), unchanged
G -C "$S" merge -q --no-ff -m "owner merges factory/two" factory/two
G -C "$S" checkout -q -b side; echo s > "$S/side.txt"; G -C "$S" add side.txt; G -C "$S" commit -q -m side; G -C "$S" branch factory/three side; G -C "$S" checkout -q main; rm -f "$S/side.txt"
three0="$(G -C "$S" rev-parse factory/three)"
sed 's/^# .*/# Item three/' tests/fixtures/item-clear.md > "$A/inbox/three.md"
bin/site-run "$AR" >"$AGENT_FACTORY_HOME/o5" 2>&1; [ $? = 1 ]; ok "item three held for approval" $?
bin/site-approve "$AR" three >/dev/null; bin/site-run "$AR" three >"$AGENT_FACTORY_HOME/o6" 2>&1; [ $? = 1 ]; ok "export over a non-ancestor factory/three refused (exit 1)" $?
[ "$(G -C "$S" rev-parse factory/three)" = "$three0" ] && [ "$(last_event three)" = "held stuck" ]; ok "... branch unchanged, held stuck" $?

# ---- the source's main rewritten (not a fast-forward): held stuck, nothing built
G -C "$S" reset -q --hard "$main0"; echo "other" >> "$S/a.txt"; G -C "$S" commit -q -am "rewritten"
sed 's/^# .*/# Item four/' tests/fixtures/item-clear.md > "$A/inbox/four.md"
bin/site-run "$AR" >"$AGENT_FACTORY_HOME/o7" 2>&1; [ $? = 1 ]; ok "rewritten source main: item held (exit 1)" $?
python3 -I - "$AGENT_FACTORY_HOME/events/$(cat "$AR/.factory/id").jsonl" "$A/items/four/runs" <<'PY'; ok "held stuck in events and sidecar; nothing built; message says so" $?
import glob, json, sys
ev = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["item"] == "four"]
assert ev[-1]["stage"] == "held" and ev[-1]["reason"] == "stuck", ev[-1]
assert not any(e["stage"] == "building" for e in ev)
s = [json.load(open(f)) for f in sorted(glob.glob(sys.argv[2] + "/four-2*.json"))][-1]
assert s["held_reason"] == "stuck" and "fast-forward" in s["outcome"], s
PY
git -C "$R" fsck --no-dangling >/dev/null 2>&1; ok "trusted repo still sound" $?
exit $fail
