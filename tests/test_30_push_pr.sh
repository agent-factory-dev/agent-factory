#!/usr/bin/env bash
# Finish step push-pr: after the owner's approval the factory scans every commit it would push, pushes the item's branch
# to the area repo's own origin (a github.com URL rewritten by insteadOf to a local bare repo here, never a real one) and
# opens a pull request with gh (a stub on PATH that records its arguments and answers auth/repo/pr calls). A finding
# holds scan-finding with nothing pushed (a sha-bound waiver lets it through); a merged PR is done; a closed one is held
# pr-closed; a fork's PR or a moved head is never taken for ours. Stub claude only; temp AGENT_FACTORY_HOME; no network.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-30.XXXXXX")" && pwd -P)" || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${T:?}"' EXIT
export AGENT_FACTORY_HOME="$T/home"
if ! tests/make-stub-claude.sh "$T/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$T/claude-stub"
bin/factory-install >/dev/null || { echo "FAIL factory-install into the temp home"; exit 1; }
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { git -c core.hooksPath=/dev/null -c user.name=t -c user.email=t@t -c commit.gpgsign=false "$@"; }
. tests/site-file.sh

# ---- the stub gh: logs every call but the wall's auth check; answers from files beside it. head-<n>: PR n's branch;
# state-<n> or state: pr view's state; nologin: not logged in; fork: pr list shows a fork's PR; moved: the PR head's sha
GH="$T/ghbin"; mkdir -p "$GH"
cat > "$GH/gh" <<'SH'
#!/bin/sh
d="$(cd "$(dirname "$0")" && pwd -P)"
if [ "$1 $2" = "auth status" ]; then
  case "${GH_CONFIG_DIR:-}" in */.factory/gh) echo "You are not logged into any GitHub hosts." >&2; exit 1 ;; esac  # the wall's row
  if [ -e "$d/nologin" ]; then echo "You are not logged into any GitHub hosts." >&2; exit 1; fi
  exit 0
fi
{ printf 'CALL'; for a in "$@"; do printf ' [%s]' "$a"; done; printf '\n'; } >> "$d/log"
br=""; prev=""; for a in "$@"; do [ "$prev" = "--head" ] && br="$a"; prev="$a"; done
sha() { if [ -f "$d/moved" ]; then cat "$d/moved"; else git --git-dir="$(cat "$d/origin")" rev-parse "refs/heads/$1" 2>/dev/null; fi; }
case "$1 $2" in
  "repo view") printf '{"nameWithOwner":"%s","defaultBranchRef":{"name":"main"}}\n' "$3" ;;
  "pr list") if [ -f "$d/fork" ]; then printf '[{"url":"https://github.com/x/r/pull/99","headRefOid":"%s","isCrossRepository":true}]\n' "$(sha "$br")"; exit 0; fi
             n=""; for f in "$d"/head-*; do [ -f "$f" ] && [ "$(cat "$f")" = "$br" ] && n="${f##*-}"; done
             if [ -n "$n" ]; then printf '[{"url":"https://github.com/o/r/pull/%s","headRefOid":"%s","isCrossRepository":false}]\n' "$n" "$(sha "$br")"; else echo '[]'; fi ;;
  "pr create") n=$(( $(cat "$d/n" 2>/dev/null || echo 6) + 1 )); echo "$n" > "$d/n"; echo "$br" > "$d/head-$n"; echo "https://github.com/o/r/pull/$n" ;;
  "pr view") n="${3##*/}"; st="$(cat "$d/state-$n" 2>/dev/null || cat "$d/state" 2>/dev/null || echo OPEN)"
             printf '{"state":"%s","headRefOid":"%s","isCrossRepository":false}\n' "$st" "$(sha "$(cat "$d/head-$n")")" ;;
  *) echo "stub gh: unknown call: $*" >&2; exit 1 ;;
esac
SH
chmod +x "$GH/gh"; export PATH="$GH:$PATH"
creates() { grep -c '^CALL \[pr\] \[create\]' "$GH/log" 2>/dev/null || true; }

# ---- a git area whose origin is github.com/o/r (push URL; the fetch URL is another repo), rewritten to a bare repo
O="$T/origin.git"; G init -q --bare -b main "$O"; echo "$O" > "$GH/origin"
AR="$T/areas/docs"; A="$AR/.factory"; R="$A/repo"; mkdir -p "$AR"
G -C "$AR" init -q -b main; printf '# docs\n' > "$AR/README.md"
printf -- '---\nsite: docs\nversion: 1\nscan_deny:\n  - Acmecorp\nsettings:\n  finish: push-pr\n  branch: "docs/{issue}-{slug}"\n---\n\n## Kinds of work\n### Task\n- For: any piece of work.\n- Checks: every "Done when" line is met.\n' > "$AR/factory.md"
mkdir -p "$AR/.github/workflows"; printf 'name: ci\non:\n  push:\n    branches: [main]\njobs: {}\n' > "$AR/.github/workflows/ci.yml"
printf 'name: manual\n"on": workflow_dispatch\njobs: {}\n' > "$AR/.github/workflows/manual.yml"
G -C "$AR" add README.md factory.md .github && G -C "$AR" commit -qm first && G -C "$AR" remote add origin https://github.com/o/fetchonly.git \
  && G -C "$AR" config remote.origin.pushurl https://github.com/o/r.git && G -C "$AR" config "url.$O.insteadOf" https://github.com/o/r.git \
  && G -C "$AR" push -q origin main
main0="$(G -C "$AR" rev-parse main)"
bin/site-new "$AR" >/dev/null && approve_new "$AR" && pin_area "$AR"; ok "site-new, approve and pin a git area with finish: push-pr" $?
[ "$(python3 -I bin/factory-config "$AR" branch)" = "docs/{issue}-{slug}" ]; ok "factory-config branch is the site's template" $?
EV() { cat "$AGENT_FACTORY_HOME/events/$(cat "$A/id").jsonl"; }
last_event() { EV | python3 -I -c "
import json,sys
e=[json.loads(l) for l in sys.stdin if json.loads(l)['item']==sys.argv[1]][-1]
print(e['stage'], e.get('reason',''))" "$1"; }
events() { EV | python3 -I -c "
import json,sys
print('\n'.join(e['stage'] + ' ' + e['actor'] + ' ' + e['doing'] for e in map(json.loads, sys.stdin) if e['item']==sys.argv[1]))" "$1"; }
J() { python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); print(d.get('state'), d.get('held_reason') or '', d.get(sys.argv[2]) or '')" "$A/items/$1/journal.json" "${2:-stage}"; }
branches() { G --git-dir="$O" for-each-ref --format='%(refname)' refs/heads | sort | tr '\n' ' '; }
new_item() { { printf '%s\n' "$2"; sed 1d tests/fixtures/item-clear.md; } > "$A/inbox/$1.md"; bin/site-run "$AR" >"$T/new-$1" 2>&1; [ "$(J "$1")" = "held needs-approval finish-pr" ]; }
tip() { git -C "$R" rev-parse "refs/factory/$1"; }

# ---- item one (Issue: #12): PASS, held for approval, nothing pushed yet
{ sed -n 1p tests/fixtures/item-clear.md; printf '\nIssue: #12\n'; sed 1d tests/fixtures/item-clear.md; } > "$A/inbox/one.md"
bin/site-run "$AR" >"$T/o1" 2>&1; rc=$?; [ $rc = 1 ] || cat "$T/o1"; [ $rc = 1 ] && [ "$(last_event one)" = "held needs-approval" ]; ok "one: PASS, then held needs-approval (push is red)" $?
[ "$(branches)" = "refs/heads/main " ] && [ ! -e "$GH/log" ]; ok "one: nothing pushed and gh not called before the approval" $?
tip1="$(tip one)"

# ---- approve: gh checked first, scan clean, branch pushed to origin's push URL, PR opened with --repo, Closes #12
bin/site-approve "$AR" one >"$T/a0" 2>&1; ok "site-approve one" $?
grep -q "Pushing runs this repo's CI with the repo's secrets" "$T/a0" && grep -q "\.github/workflows/ci\.yml" "$T/a0" && ! grep -q manual.yml "$T/a0"; ok "one: the approval says the push runs CI and lists the workflow with on: push (not the manual one)" $?
bin/site-run "$AR" one >"$T/o2" 2>&1; rc=$?; [ $rc = 1 ] || cat "$T/o2"; [ $rc = 1 ]; ok "one: approved run ends held (exit 1): waiting on its PR" $?
B1="docs/12-add-a-version-flag-to-the-greet-script"
[ "$(G --git-dir="$O" rev-parse "refs/heads/$B1" 2>/dev/null)" = "$tip1" ]; ok "one: the push URL's repo has $B1 at the checked commit (the fetch URL was never used)" $?
[ "$(G --git-dir="$O" rev-parse main)" = "$main0" ] && [ "$(branches)" = "refs/heads/$B1 refs/heads/main " ]; ok "one: origin's main untouched; no other branch" $?
grep -q '^CALL \[repo\] \[view\] \[o/r\]' "$GH/log"; ok "one: gh repo view o/r (the repository resolves, its default branch is the base)" $?
grep -q '^CALL \[pr\] \[list\] \[--repo\] \[o/r\] \[--head\] \['"$B1"'\]' "$GH/log"; ok "one: looked for an open PR of that branch first" $?
grep -q '^CALL \[pr\] \[create\] \[--repo\] \[o/r\] \[--base\] \[main\] \[--head\] \['"$B1"'\] \[--title\] \[Add a --version flag to the greet script (#12)\] \[--body\] \[Closes #12$' "$GH/log"; ok "one: gh pr create --repo o/r against main, title with (#12), body starts Closes #12" $?
[ "$(J one pr_url)" = "held pr-open https://github.com/o/r/pull/7" ] && [ "$(last_event one)" = "held pr-open" ]; ok "one: held pr-open, the PR address in its journal" $?
[ "$(J one pr_branch)" = "held pr-open $B1" ] && ls "$A/items/one/"approved-used-* >/dev/null 2>&1 && [ ! -e "$A/items/one/approved" ]; ok "one: branch in the journal; the approval is used up" $?
git -C "$R" merge-base --is-ancestor "$tip1" main; [ $? = 1 ] && [ "$(git -C "$R" for-each-ref | grep -vc 'refs/heads/main\|refs/factory/\|refs/factory-source/main')" = 0 ]; ok "one: no local merge into the trusted main; no ref written for origin (refs/factory-source/main: the refresh from the area)" $?
python3 -I - "$A/items/one/runs" <<'PY'; ok "one: the record's sidecar names the PR, the finish step and a clean scan" $?
import glob, json, sys
s = json.load(open(sorted(glob.glob(sys.argv[1] + "/one-2*.json"))[-1]))
assert s["held_reason"] == "pr-open" and s["pr_url"] == "https://github.com/o/r/pull/7" and s["finish"] == "push-pr", s
assert "public-repo scan: clean" in open(sorted(glob.glob(sys.argv[1] + "/one-2*.md"))[-1]).read()
PY

# ---- while the PR is open: a named run says so and changes nothing; a plain run has nothing to do
n1="$(ls "$A/items/one/runs" | wc -l)"
bin/site-run "$AR" one >"$T/o3" 2>&1; [ $? = 1 ] && grep -q "waits for its pull request" "$T/o3" && [ "$(ls "$A/items/one/runs" | wc -l)" = "$n1" ]; ok "one: PR still open: a named run says so, writes no record" $?
bin/site-run "$AR" >"$T/o4" 2>&1; [ $? = 0 ] && grep -q "nothing to run" "$T/o4" && [ "$(J one)" = "held pr-open finish-pr" ]; ok "one: PR still open: a plain run takes nothing" $?

# ---- the PR merged: a plain run marks it done
echo MERGED > "$GH/state-7"
bin/site-run "$AR" >"$T/o5" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o5"; [ $rc = 0 ] && [ "$(J one)" = "done  finish-pr" ] && [ "$(last_event one)" = "done " ]; ok "one: PR merged -> a plain run marks it done" $?
grep -q '^CALL \[pr\] \[view\] \[https://github.com/o/r/pull/7\] \[--json\] \[state,headRefOid,isCrossRepository\]$' "$GH/log"; ok "one: the state came from gh pr view <url> (state, head, fork)" $?
[ "$(creates)" = 1 ]; ok "one: one PR opened in all" $?

# ---- item two: a planted home path -> held scan-finding, nothing pushed; then a sha-bound waiver lets it through
{ printf '# Item two\n\nstub-text: see /%s/someone/notes.txt\n' Users; sed 1d tests/fixtures/item-clear.md; } > "$A/inbox/two.md"
bin/site-run "$AR" >"$T/o6" 2>&1; [ $? = 1 ] && bin/site-approve "$AR" two >/dev/null; ok "two: PASS, held, approved" $?
before="$(branches)"
bin/site-run "$AR" two >"$T/o7" 2>&1; rc=$?; [ $rc = 1 ] || cat "$T/o7"; [ $rc = 1 ] && [ "$(J two)" = "held scan-finding finish-pr" ] && [ "$(last_event two)" = "held scan-finding" ]; ok "two: held scan-finding" $?
grep -q "home path: stub-two.txt:2 (commit " "$T/o7" && grep -rq "home path: stub-two.txt:2" "$A/items/two/runs/"; ok "two: the finding is shown as file:line and commit (output and record)" $?
! grep -rq "someone" "$T/o7" "$A/items/two/runs/"two-2*.md; ok "two: the matched text itself is never printed" $?
[ "$(branches)" = "$before" ] && [ "$(creates)" = 1 ] && [ -e "$A/items/two/approved" ]; ok "two: nothing pushed, no PR, the approval not used" $?
tip2="$(tip two)"
bin/site-approve "$AR" two --scan >"$T/w1" 2>&1; [ $? = 0 ] && grep -q "home path: stub-two.txt:2" "$T/w1" && grep -q -- "--scan ${tip2:0:12}" "$T/w1" && ! grep -q someone "$T/w1" && [ ! -e "$A/items/two/scan-waived" ]; ok "two: site-approve --scan shows every finding (masked) and the commit; writes nothing" $?
bin/site-approve "$AR" two --scan 0123456789ab >/dev/null 2>&1; [ $? = 1 ] && [ ! -e "$A/items/two/scan-waived" ]; ok "two: --scan with another commit is refused" $?
bin/site-approve "$AR" two --scan "${tip2:0:12}" >/dev/null && [ -e "$A/items/two/scan-waived" ]; ok "two: --scan <the commit> writes the waiver" $?
bin/site-run "$AR" two >"$T/o7b" 2>&1; rc=$?; [ $rc = 1 ] || cat "$T/o7b"
[ "$(J two)" = "held pr-open finish-pr" ] && [ "$(G --git-dir="$O" rev-parse -q --verify refs/heads/factory/two-item-two)" = "$tip2" ]; ok "two: waived: the same commit is pushed and its PR opened" $?
ls "$A/items/two/"scan-waived-used-* >/dev/null 2>&1 && grep -rq "waived by the owner" "$A/items/two/runs/" && events two | grep -q "^checking-work person public-repo scan: 1 finding(s) waived by a person for ${tip2:0:10}"; ok "two: the waiver is recorded (record, event) and kept as used" $?
echo MERGED > "$GH/state-8"; bin/site-run "$AR" >/dev/null 2>&1; [ "$(J two)" = "done  finish-pr" ]; ok "two: merged, done" $?

# ---- item four: a scan_deny word -> held; a waiver naming another commit is stale: scanned again and held
{ printf '# Item four\n\nstub-text: made for ACMECORP only\n'; sed 1d tests/fixtures/item-clear.md; } > "$A/inbox/four.md"
bin/site-run "$AR" >/dev/null 2>&1; bin/site-approve "$AR" four >/dev/null; bin/site-run "$AR" four >"$T/o8" 2>&1
[ "$(J four)" = "held scan-finding finish-pr" ] && grep -q "scan_deny word #1: stub-four.txt:2" "$T/o8" && ! grep -qi acmecorp "$T/o8"; ok "four: a scan_deny word (any case) holds scan-finding, the word not printed" $?
python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); json.dump({'sha': 'f'*40, 'findings': d['scan_findings']}, open(sys.argv[2], 'w'))" "$A/items/four/journal.json" "$A/items/four/scan-waived"
before="$(branches)"; bin/site-run "$AR" four >"$T/o8b" 2>&1
[ "$(J four)" = "held scan-finding finish-pr" ] && [ "$(branches)" = "$before" ] && ls "$A/items/four/"scan-waived-stale-* >/dev/null 2>&1; ok "four: a waiver naming another commit: scanned again, held, nothing pushed (kept as stale)" $?
python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); json.dump({'sha': d['scan_sha'], 'digest': '0'*64, 'findings': d['scan_findings']}, open(sys.argv[2], 'w'))" "$A/items/four/journal.json" "$A/items/four/scan-waived"
bin/site-run "$AR" four >/dev/null 2>&1; [ "$(J four)" = "held scan-finding finish-pr" ] && [ "$(branches)" = "$before" ] && [ "$(ls -d "$A/items/four/"scan-waived-stale-* | wc -l)" -eq 2 ] && [ ! -e "$A/items/four/scan-waived" ]; ok "four: a same-commit waiver for other findings (hash of the full list differs): held, set aside as stale" $?
bin/site-approve "$AR" four --scan "$(tip four | cut -c1-12)" >/dev/null && bin/site-run "$AR" four >/dev/null 2>&1; [ "$(J four)" = "held pr-open finish-pr" ]; ok "four: a new --scan for the same commit then works: pushed" $?

# ---- item gone: a secret added in one commit and removed in the next: the net diff is clean, the push is not
{ printf '# Item gone\n\nstub-text-removed: key = ghp_%s\n' "$(printf 'z%.0s' $(seq 30))"; sed 1d tests/fixtures/item-clear.md; } > "$A/inbox/gone.md"
bin/site-run "$AR" >/dev/null 2>&1; [ -z "$(git -C "$R" diff "$(git -C "$R" merge-base main refs/factory/gone)" refs/factory/gone -- gone.txt)" ]; ok "gone: the net diff has no gone.txt" $?
bin/site-approve "$AR" gone >/dev/null; bin/site-run "$AR" gone >"$T/o9" 2>&1
[ "$(J gone)" = "held scan-finding finish-pr" ] && grep -q "secret (github token): gone.txt:1 (commit " "$T/o9"; ok "gone: every pushed commit is scanned: held scan-finding on the commit that added it" $?

# ---- item five: gh not logged in -> held before anything is pushed; the approval still holds: site-run resumes
new_item five "$(sed -n 1p tests/fixtures/item-clear.md)
Issue: #12"; ok "five: PASS, held needs-approval" $?
bin/site-approve "$AR" five >/dev/null; touch "$GH/nologin"; before="$(branches)"; n0="$(creates)"
bin/site-run "$AR" five >"$T/o10" 2>&1; [ $? = 1 ] && [ "$(J five)" = "held stuck finish-pr" ] && grep -q "not logged in" "$T/o10" && [ "$(branches)" = "$before" ] && [ "$(creates)" = "$n0" ]; ok "five: gh not logged in: held stuck, nothing pushed, no PR" $?
rm -f "$GH/nologin"; touch "$GH/fork"
bin/site-run "$AR" five >"$T/o11" 2>&1; rc=$?; [ $rc = 1 ] || cat "$T/o11"
[ "$(J five)" = "held pr-open finish-pr" ] && [ "$(J five pr_branch)" = "held pr-open $B1-five" ]; ok "five: logged in again: site-run <item> resumes on the same approval; the same issue's branch gets -five" $?
[ "$(creates)" = "$((n0 + 1))" ] && [ "$(J five pr_url)" != "held pr-open https://github.com/x/r/pull/99" ]; ok "five: a fork's open PR with that branch name is not taken: its own PR is opened" $?
rm -f "$GH/fork"; git -C "$R" rev-parse main > "$GH/moved"
bin/site-run "$AR" >"$T/o12" 2>&1; [ "$(J five)" = "held stuck finish-pr" ] && grep -q "no longer has the checked commit" "$T/o12"; ok "five: the PR's head is no longer the pushed commit: held stuck, never done" $?
rm -f "$GH/moved"

# ---- item ghwf: a change to .github/** is red and shown first; only the typed commit approves it
{ printf '# Item ghwf\n\nstub-file: .github/workflows/ci.yml\n'; sed 1d tests/fixtures/item-clear.md; } > "$A/inbox/ghwf.md"
bin/site-run "$AR" >/dev/null 2>&1; tipw="$(tip ghwf)"
bin/site-approve "$AR" ghwf >"$T/a1" 2>&1; [ $? = 1 ] && grep -q "^+++ b/.github/workflows/ci.yml" "$T/a1" && grep -q -- "--red ${tipw:0:12}" "$T/a1" && [ ! -e "$A/items/ghwf/approved" ]; ok "ghwf: .github/** shown first, nothing approved" $?
bin/site-approve "$AR" ghwf --red 0123456789ab >/dev/null 2>&1; [ $? = 1 ] && [ ! -e "$A/items/ghwf/approved" ]; ok "ghwf: --red with another commit is refused" $?
bin/site-approve "$AR" ghwf --red "${tipw:0:12}" >/dev/null && [ -e "$A/items/ghwf/approved" ]; ok "ghwf: --red <the commit> approves" $?
grep -q "^red approved: $tipw$" "$A/items/ghwf/approved"; ok "ghwf: the approval file records the red approval of that commit" $?
printf 'approved sha: %s\napproved at: 2026-01-01T00:00:00Z\n' "$tipw" > "$A/items/ghwf/approved"; before="$(branches)"
bin/site-run "$AR" ghwf >"$T/a2" 2>&1; [ "$(J ghwf)" = "held needs-approval finish-pr" ] && [ "$(branches)" = "$before" ] && grep -q -- "--red <sha>" "$T/a2"; ok "ghwf: a plain approval file (as local-merge writes) never pushes .github/**: site-run holds needs-approval" $?
bin/site-approve "$AR" ghwf --red "${tipw:0:12}" >/dev/null && bin/site-run "$AR" ghwf >/dev/null 2>&1; [ "$(J ghwf)" = "held pr-open finish-pr" ]; ok "ghwf: approved with --red: pushed, PR open" $?

# ---- item three (no issue): default branch name, no Closes; PR closed unmerged -> pr-closed; reopened -> pr-open
new_item three '# Item three'; bin/site-approve "$AR" three >/dev/null; bin/site-run "$AR" three >"$T/o13" 2>&1; rc=$?
[ $rc = 1 ] && [ "$(J three)" = "held pr-open finish-pr" ] && G --git-dir="$O" rev-parse -q --verify refs/heads/factory/three-item-three >/dev/null; ok "three: no issue: pushed as factory/three-item-three, held pr-open" $?
grep '^CALL \[pr\] \[create\]' "$GH/log" | tail -n 1 | grep -q '\[--title\] \[Item three\] \[--body\] \[Built and checked' && ! grep '^CALL \[pr\] \[create\]' "$GH/log" | tail -n 1 | grep -q Closes; ok "three: title without (#N), no Closes line" $?
n3="$(cat "$GH/n")"; echo CLOSED > "$GH/state-$n3"
bin/site-run "$AR" --all >"$T/o14" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o14"
[ $rc = 0 ] && [ "$(J three)" = "held pr-closed finish-pr" ] && [ "$(last_event three)" = "held pr-closed" ] && [ "$(J ghwf)" = "held pr-open finish-pr" ]; ok "three: PR closed unmerged -> site-run --all holds it pr-closed (the other open PR untouched)" $?
echo OPEN > "$GH/state-$n3"
bin/site-run "$AR" three >/dev/null 2>&1; [ "$(J three)" = "held pr-open finish-pr" ]; ok "three: the PR reopened: a named run holds it pr-open again" $?

# ---- item six: the owner's unpushed local commit would go out with the branch: held, nothing pushed, until pushed
echo "local only" > "$AR/local.txt"; G -C "$AR" add local.txt; G -C "$AR" commit -qm "local, not pushed"
new_item six '# Item six'; ok "six: PASS, held needs-approval" $?
git -C "$R" merge-base --is-ancestor "$(G -C "$AR" rev-parse main)" refs/factory/six; ok "six: the trusted main followed the area's local main" $?
bin/site-approve "$AR" six >/dev/null; before="$(branches)"
bin/site-run "$AR" six >"$T/o15" 2>&1; [ "$(J six)" = "held stuck finish-pr" ] && grep -q "1 commit(s) that origin's main lacks" "$T/o15" && [ "$(branches)" = "$before" ]; ok "six: held stuck naming the unpushed commit count; nothing pushed" $?
G -C "$AR" push -q origin main
bin/site-run "$AR" six >"$T/o16" 2>&1; [ "$(J six)" = "held pr-open finish-pr" ]; ok "six: once the owner pushed main: site-run <item> resumes and pushes" $?

# ---- the origin: github.com only, no credentials in the URL, there must be one; templates
cp tests/fixtures/item-clear.md "$A/inbox/seven.md"
G -C "$AR" config --unset remote.origin.pushurl; G -C "$AR" remote set-url origin "$O"
bin/site-run "$AR" >"$T/o17" 2>&1; [ $? = 2 ] && grep -q "not a github.com repository" "$T/o17" && [ -e "$A/inbox/seven.md" ]; ok "a non-github.com origin: site-run refuses (exit 2), the item stays in the inbox" $?
AT="@"; G -C "$AR" remote set-url origin "https://tok${AT}github.com/o/r.git"  # built at run time: no URL with a user in the repo
bin/site-run "$AR" >"$T/o18" 2>&1; [ $? = 2 ] && grep -q "user name or token" "$T/o18" && ! grep -q tok@ "$T/o18"; ok "an origin URL holding a token: refused, the token not printed" $?
G -C "$AR" remote remove origin
bin/site-run "$AR" >"$T/o19" 2>&1; [ $? = 2 ] && grep -q "no origin remote" "$T/o19"; ok "no origin remote: refused (exit 2)" $?
sed 's#branch: "docs/{issue}-{slug}"#branch: "docs/{slug}"#' "$AR/factory.md" | bin/recipe-check --stdin "$AR" 2>&1 | grep -q "must hold {id} or {issue}"; ok "recipe-check refuses a branch template without {id} or {issue}" $?
sed 's#branch: "docs/{issue}-{slug}"#branch: "x/{who}"#' "$AR/factory.md" | bin/recipe-check --stdin "$AR" 2>&1 | grep -q "only placeholders"; ok "recipe-check refuses an unknown placeholder" $?
sed 's#branch: "docs/{issue}-{slug}"#branch: "{id}-{slug}"#' "$AR/factory.md" | bin/recipe-check --stdin "$AR" 2>&1 | grep -q "must start with a plain folder"; ok "recipe-check refuses a template with no literal folder first" $?
for lv in green amber; do
  python3 -I -c "import sys; print(open(sys.argv[1]).read().replace('settings:', 'approvals:\n  push: ' + sys.argv[2] + '\nsettings:', 1), end='')" "$AR/factory.md" "$lv" \
    | bin/recipe-check --stdin "$AR" 2>&1 | grep -q "push is $lv, below the core level red"; ok "recipe-check refuses push: $lv (the push always waits for site-approve)" $?
done
sed 's#  - Acmecorp#  - "a"#' "$AR/factory.md" | bin/recipe-check --stdin "$AR" 2>&1 | grep -q "scan_deny"; ok "recipe-check refuses a one-letter scan_deny word" $?

# ---- the scan itself, on a real repo: per commit; \x01/\x02 bytes in a message or a file hide nothing; quoted names
python3 -I - "$ROOT" "$T/scanrepo" <<'PY'; ok "lib/scan.py: every commit; control bytes in a message or file, odd file names, authors, PR text" $?
import importlib.util, os, subprocess, sys
s = importlib.util.spec_from_file_location("scan", sys.argv[1] + "/lib/scan.py"); scan = importlib.util.module_from_spec(s); s.loader.exec_module(scan)
r = sys.argv[2]
env = {**os.environ, "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "C", "GIT_COMMITTER_EMAIL": "c@x"}
def g(*a, input=None):
    return subprocess.run(["git", "-C", r, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *a], input=input, capture_output=True, check=True, env=env).stdout
subprocess.run(["git", "init", "-q", "-b", "main", r], check=True)
open(f"{r}/a", "w").write("base\n"); g("add", "a"); g("commit", "-qm", "base"); base = g("rev-parse", "HEAD").decode().strip()
tok = "ghp_" + "c" * 30
open(f"{r}/b", "w").write("x\n"); g("add", "b"); g("commit", "-q", "-m", "m\x01y\x02\nsee " + tok)      # control bytes, then a secret, in a message
open(f"{r}/c", "w").write("one \x01 two \x02\nkey " + tok + "\n"); g("add", "c"); g("commit", "-qm", "c")  # and in a file
for name in ("t\tghp_" + "d" * 30, 'q"ghp_' + "e" * 30, "n\nghp_" + "f" * 30, "empty"):                      # names git quotes; an empty file
    open(os.path.join(r, name), "w").write("" if name == "empty" else "ok\n")
g("add", "-A"); g("commit", "-qm", "names")
open(f"{r}/c", "w").write("clean\n"); g("add", "c"); g("commit", "-qm", "remove the secret again")
tip = g("rev-parse", "HEAD").decode().strip()
f = scan.findings(g, tip, [base], home="/nonexistent-home", extra=(("PR body", "https://u:hunter22" + "@" + "x.org/"),))
txt = "\n".join(f)
assert any(x.startswith("secret (github token): commit ") and "message:" in x for x in f), txt
assert any(x.startswith("secret (github token): c:2 (commit ") for x in f), txt
for name in ("t\tghp_" + "d" * 30, 'q"ghp_' + "e" * 30, "n\nghp_" + "f" * 30):
    assert f"secret (github token): {name} (file name)" in f, (name, txt)
assert "secret (password in a url): PR body:1" in f, txt
assert not any("commit " + base[:10] in x for x in f), txt  # what origin has is not scanned
env["GIT_COMMITTER_NAME"] = "/home/bot"; g("commit", "-q", "--allow-empty", "-m", "e")
assert any(x.endswith("committer:1") and x.startswith("home path: commit ") for x in scan.findings(g, "HEAD", [base], home="/nonexistent-home"))
assert scan.findings(g, base, [], home="/nonexistent-home") == []
try:
    scan.findings(lambda *a, input=None: b"not a sha\n", "t")
    raise SystemExit("no ScanError on a bad rev-list")
except scan.ScanError:
    pass
PY
exit $fail
