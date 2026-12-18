#!/usr/bin/env bash
# Item 22: the queue runner (site-run --all), the usage-limit and needs-login holds, an unknown or empty result held,
# alerts sent after the record (and again when left "sending"), site-add. A stub claude (compiled, answering by
# role, in the real result shape); temp AGENT_FACTORY_HOME only. The reset is faked inside the stub's own output.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
H="$AGENT_FACTORY_HOME"
unset FACTORY_STUB FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# the stub claude: by role. Per item (the builder's folder name): $H/limit-<id> holds a usage-limit reset (epoch, or
# "+<seconds from now>" or "none"; used once), $H/mode-<id> one of weird, outage, empty, error, slow, bg; $H/outage: every item
# check answers 529 Overloaded (an API outage). A session's env is an allowlist: files, not env.
cat > "$H/claude.sh" <<'SH'
#!/bin/sh
H="$AGENT_FACTORY_HOME"
ok() { printf '{"type":"result","subtype":"success","is_error":false,"result":"%s","usage":{"input_tokens":3,"output_tokens":4}}\n' "$1"; }
[ -e "$H/nologin" ] && { echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1; }
case "$*" in
*agent-factory:builder*)
  n=$(basename "$PWD")
  if [ -e "$H/limit-$n" ]; then
    r=$(cat "$H/limit-$n"); mv "$H/limit-$n" "$H/limit-$n.used"
    case "$r" in +*) r=$(( $(date +%s) + ${r#+} )); echo "$r" > "$H/limit-$n.epoch";; esac
    if [ "$r" = none ]; then t="Claude AI usage limit reached"; else t="Claude AI usage limit reached|$r"; fi
    printf '{"type":"result","subtype":"success","is_error":true,"terminal_reason":"api_error","api_error_status":429,"api_error":"usage_limit_reached","result":"%s"}\n' "$t"
    exit 1
  fi
  case "$(cat "$H/mode-$n" 2>/dev/null)" in
  weird) echo '{"type":"result","subtype":"success","is_error":true,"result":"something the factory has never seen"}'; exit 1;;
  outage) echo '{"type":"result","subtype":"success","is_error":true,"api_error_status":529,"result":"API Error: 529 Overloaded"}'; exit 1;;
  empty) echo '{"type":"result","subtype":"success","is_error":false,"result":""}'; exit 0;;
  error) echo '{"type":"result","subtype":"error_max_turns","is_error":false,"result":"PASS"}'; exit 0;;
  slow) : > "$H/slow-started"; sleep 3;;
  esac
  echo "built $n" > "built-$n.txt"; git add -A >/dev/null 2>&1; git -c user.name=a -c user.email=a@b commit -qm built >/dev/null 2>&1
  ok "built" ;;
*agent-factory:checker*) ok 'PASS\n\nok' ;;
*) [ -e "$H/outage" ] && { echo '{"type":"result","subtype":"success","is_error":true,"api_error_status":529,"result":"API Error: 529 Overloaded"}'; exit 1; }
   ok '{\"questions\": [], \"kind\": \"Task\"}' ;;
esac
SH
chmod +x "$H/claude.sh"
if ! tests/make-stub-claude.sh "$H/claude-stub" "$H/claude.sh"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
bin/factory-install >/dev/null
A="$H/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh  # the site file: factory.md on the trusted main, approved by its typed hash (item 27b)
bin/site-new "$A" >/dev/null; approve_new "$A"; S="$A/.factory"
bin/factory-install --area "$A" >/dev/null  # the area's pinned plugin copy (27d)
sed_site_file "$A" 's/items_per_day: 5/items_per_day: 100/'
src() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$H/$1.md"; }
add() { src "$1"; bin/site-add "$A" "$H/$1.md" >/dev/null; }
jget() { python3 -I -c "import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2]))" "$S/items/$1/journal.json" "$2"; }
all() { bin/site-run "$A" --all >"$H/all.out" 2>&1; }
recs() { ls "$S"/items/*/runs/*-2*.md 2>/dev/null | grep -vc -- '-check-'; }

# ---- 1. site-add: copies into the inbox; refuses a clash, a link, a folder, a name that is not .md; never overwrites
src a; bin/site-add "$A" "$H/a.md" >/dev/null; rc=$?
[ $rc = 0 ] && cmp -s "$H/a.md" "$S/inbox/a.md" && [ -f "$H/a.md" ]; ok "site-add copies the file into inbox/ (the original stays)" $?
echo changed > "$H/a2"; mkdir -p "$H/other"; cp "$H/a2" "$H/other/a.md"
bin/site-add "$A" "$H/other/a.md" 2>"$H/err"; rc=$?
[ $rc = 1 ] && cmp -s "$H/a.md" "$S/inbox/a.md" && grep -q "never overwritten" "$H/err"; ok "site-add refuses a name already in the inbox; the inbox file is unchanged" $?
ln -s "$H/a.md" "$H/link.md"; bin/site-add "$A" "$H/link.md" 2>/dev/null; rc=$?
[ $rc = 1 ] && [ ! -e "$S/inbox/link.md" ]; ok "site-add refuses a symbolic link" $?
mkdir "$H/dir.md"; bin/site-add "$A" "$H/dir.md" 2>/dev/null; rc=$?
[ $rc = 1 ] && [ ! -e "$S/inbox/dir.md" ]; ok "site-add refuses a folder" $?
cp "$H/a.md" "$H/notes.txt"; bin/site-add "$A" "$H/notes.txt" 2>/dev/null; rc=$?
[ $rc = 1 ] && [ ! -e "$S/inbox/notes.txt" ]; ok "site-add refuses a name not ending in .md" $?
[ -z "$(ls -A "$S/inbox" | grep -v '^a.md$')" ]; ok "site-add left no temp file in the inbox" $?

# ---- 2. three items: --all runs all three, oldest first, and exits 0; a second --all does nothing
add b; add c
all; rc=$?
[ $rc = 0 ] && [ "$(jget a state)" = done ] && [ "$(jget b state)" = done ] && [ "$(jget c state)" = done ]; ok "--all: three inbox items all done, exit 0" $?
grep "^DONE" "$H/all.out" | awk '{print $2}' | tr -d '\n' | grep -q '^a:b:c:$'; ok "--all took them oldest first (a, b, c)" $?
n=$(recs); all; rc=$?
[ $rc = 0 ] && [ "$(recs)" = "$n" ] && grep -q "nothing runnable left" "$H/all.out"; ok "a second --all exits 0 and runs nothing" $?

# ---- 3. a usage limit on item 2: held with the reset, item 3 untouched, distinct exit; after the reset it resumes 2 then 3
add u1; add u2; add u3; echo "+8" > "$H/limit-u2"
all; rc=$?; reset="$(cat "$H/limit-u2.epoch")"
[ $rc = 5 ] && [ "$(jget u1 state)" = done ] && [ "$(jget u2 state)" = held ] && [ "$(jget u2 held_reason)" = usage-limit ]; ok "usage limit on item 2: item 1 done, item 2 held usage-limit, --all exit 5" $?
want=$(python3 -I -c "import sys,time;print(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(int(sys.argv[1]))))" "$reset")
[ "$(jget u2 resume_after)" = "$want" ]; ok "the hold carries the reset time from the result ($want)" $?
[ -f "$S/inbox/u3.md" ] && [ ! -e "$S/items/u3" ]; ok "item 3 untouched (still in the inbox)" $?
grep -q "u2 held (usage-limit). Next: in the area folder: site-run --all after $want Record: .factory/items/u2/runs/u2-" "$S/notify.log"; ok "the alert gives the reset and names the run record" $?
all; rc=$?
[ $rc = 5 ] && [ -f "$S/inbox/u3.md" ] && [ "$(jget u2 state)" = held ]; ok "--all before the reset: exit 5, nothing run" $?
while [ "$(date +%s)" -le "$reset" ]; do sleep 1; done
all; rc=$?
[ $rc = 0 ] && [ "$(jget u2 state)" = done ] && [ "$(jget u3 state)" = done ]; ok "--all after the reset: item 2 resumed, then item 3; exit 0" $?
grep "^DONE" "$H/all.out" | awk '{print $2}' | tr -d '\n' | grep -q '^u2:u3:$'; ok "...in that order (u2, then u3)" $?
add u4; echo none > "$H/limit-u4"; all; rc=$?
python3 -I - "$S/items/u4/journal.json" <<'PY'; ok "no reset in the result: held usage-limit with the fixed back-off (60 min)" $?
import calendar, json, sys, time
d = json.load(open(sys.argv[1])); at = calendar.timegm(time.strptime(d["resume_after"], "%Y-%m-%dT%H:%M:%SZ"))
sys.exit(0 if d["held_reason"] == "usage-limit" and 3500 < at - time.time() <= 3600 else 1)
PY
[ $rc = 5 ]; ok "...and --all exits 5" $?
bin/site-run "$A" u4 >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(jget u4 state)" = done ]; ok "a person may run a usage-limit item by name before the reset (site-run <area> <item>)" $?

# ---- 4. not logged in: held needs-login, the area's login command printed and sent, --all stops; after a login it resumes
add n1; add n2; : > "$H/nologin"
all; rc=$?
[ $rc = 3 ] && [ "$(jget n1 state)" = held ] && [ "$(jget n1 held_reason)" = needs-login ] && [ -f "$S/inbox/n2.md" ]; ok "not logged in: held needs-login, --all exits 3, the next item untouched" $?
grep -qF "CLAUDE_CONFIG_DIR=$S/config claude" "$H/all.out"; ok "stderr has the area's login command (its own CLAUDE_CONFIG_DIR)" $?
grep -qF 'n1 held (needs-login). Next: in the area folder: CLAUDE_CONFIG_DIR="$PWD/.factory/config" claude, type /login, then site-run --all' "$S/notify.log"; ok "the alert has the area's login command" $?
all; rc=$?
[ $rc = 3 ] && [ "$(jget n1 held_reason)" = needs-login ] && [ "$(grep -c 'n1 held (needs-login)' "$S/notify.log")" = 1 ]; ok "still logged out: a second --all holds n1 again, but the alert is sent once (one per hold episode)" $?
rm -f "$H/nologin"; all; rc=$?
[ $rc = 0 ] && [ "$(jget n1 state)" = done ] && [ "$(jget n2 state)" = done ]; ok "logged in again: the next --all resumes n1, then n2" $?

# ---- 5. an API error (is_error true, no known pattern) stops --all (exit 4), the item not held; an empty result and an
# error subtype with is_error false (the agent's own runs) are held stuck, never passed, and --all goes on
add w1; echo weird > "$H/mode-w1"; add e1; echo empty > "$H/mode-e1"; add x1; echo error > "$H/mode-x1"; add z1
all; rc=$?
[ $rc = 4 ] && [ "$(jget w1 state)" = stopped ] && [ -f "$S/inbox/e1.md" ] && [ -f "$S/inbox/z1.md" ]; ok "an unknown API error: --all stops (exit 4), w1 stopped (not held, never a pass), the rest untouched" $?
rm -f "$H/mode-w1"; all; rc=$?
[ $rc = 0 ] && [ "$(jget w1 state)" = done ]; ok "...the next --all redoes w1's stage: done" $?
[ "$(jget e1 state)" = held ] && [ "$(jget e1 held_reason)" = stuck ] && ! git -C "$S/repo" log --oneline main | grep -q "item-e1"; ok "an empty result (is_error false): held stuck, nothing merged" $?
[ "$(jget x1 state)" = held ] && [ "$(jget x1 held_reason)" = stuck ] && ! git -C "$S/repo" log --oneline main | grep -q "item-x1"; ok "an error subtype (is_error false): held stuck, nothing merged" $?
[ "$(jget z1 state)" = done ]; ok "...and --all went on to the next item" $?

# ---- 5b. an API outage (529 Overloaded) on the item check: --all stops (exit 4), o1 not held, o2 and o3 untouched;
# after recovery --all runs all three; three outages in a row on one item end in the too-many-tries hold
add o1; add o2; add o3; : > "$H/outage"; : > "$S/notify.log"; all; rc=$?
[ $rc = 4 ] && [ "$(jget o1 state)" = stopped ] && [ "$(jget o1 held_reason)" != stuck ] && [ -f "$S/inbox/o2.md" ] && [ -f "$S/inbox/o3.md" ] \
  && [ ! -e "$S/items/o2" ] && [ ! -e "$S/items/o3" ] && ! grep -q "held" "$S/notify.log"; ok "outage: --all stops (exit 4), o1 stopped (not held, no alert), o2 and o3 still in the inbox" $?
rm -f "$H/outage"; all; rc=$?
[ $rc = 0 ] && [ "$(jget o1 state)" = done ] && [ "$(jget o2 state)" = done ] && [ "$(jget o3 state)" = done ]; ok "...after recovery the next --all runs all three (exit 0)" $?
add t1; : > "$H/outage"; for i in 1 2 3; do all; echo "$?" >> "$H/t1.rcs"; done
[ "$(tr -d '\n' < "$H/t1.rcs")" = 444 ] && [ "$(jget t1 state)" = stopped ] && [ "$(jget t1 tries)" = 3 ]; ok "outage three times in a row on t1: stopped each time (exit 4), 3 tries counted" $?
all; rc=$?; rm -f "$H/outage"
[ $rc = 0 ] && [ "$(jget t1 state)" = held ] && [ "$(jget t1 held_reason)" = stuck ] && grep -q "started 3 times" "$S"/items/t1/runs/t1-2*.md; ok "...the next run holds t1 stuck (too many tries), never a pass" $?
add g1; echo outage > "$H/mode-g1"; all; rc=$?
[ $rc = 4 ] && [ "$(jget g1 state)" = stopped ] && [ "$(jget g1 stage)" = building ]; ok "an outage in the builder's session: stopped (exit 4) in the building stage, not held" $?
rm -f "$H/mode-g1"; all; rc=$?
[ $rc = 0 ] && [ "$(jget g1 state)" = done ]; ok "...the next --all redoes the build: done" $?

# ---- 5c. an item-check crash is exit 4 (nothing judged), never 1 ("had questions")
printf '# bad\n\377\376 not utf-8\n' > "$H/bad.md"; bin/item-check "$A" "$H/bad.md" >"$H/crash.out" 2>&1; rc=$?
[ $rc = 4 ] && grep -q "item-check: crashed: UnicodeDecodeError" "$H/crash.out" && ! grep -q Traceback "$H/crash.out"; ok "item-check crash: exit 4 with one line, no traceback, never 1" $?

# ---- 6. an alert left "sending" (killed mid-send) is sent by the next pass, naming the record
python3 -I - "$S/items/e1/notified.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["status"] = "sending"; json.dump(d, open(sys.argv[1], "w"))
PY
: > "$S/notify.log"; all
grep -q "e1 held (stuck). Next: in the area folder: read .factory/items/e1/runs/e1-2[0-9TZ]*\.md, then site-run e1" "$S/notify.log" \
  && grep -q '"status": "sent"' "$S/items/e1/notified.json"; ok "a notification left sending is sent by the next pass; it names the record" $?
all; [ "$(grep -c 'e1 held' "$S/notify.log")" = 1 ]; ok "...once (a sent one is not sent again)" $?

# ---- 7. a notify lock that cannot be opened is reported (stderr and the dashboard's list), never silent
python3 -I - "$S" <<'PY' 2>"$H/lock.err"; ok "notify lock failure: reported on stderr and in notify-problems.jsonl" $?
import importlib.util, os, pathlib, sys
spec = importlib.util.spec_from_file_location("n", "lib/notify.py")
n = importlib.util.module_from_spec(spec); spec.loader.exec_module(n)
S = pathlib.Path(sys.argv[1]); h = S / "items" / "e1"
os.rename(h / "notified.lock", h / "notified.lock.bak"); os.symlink("/nonexistent/x", h / "notified.lock")
n.tell(S, h, "test", "e1", "held", "unclear")
os.unlink(h / "notified.lock"); os.rename(h / "notified.lock.bak", h / "notified.lock")
p = n.problems(S)
sys.exit(0 if p and p[-1]["item"] == "e1" and "notified.lock" in p[-1]["problem"] else 1)
PY
grep -q "cannot open notified.lock" "$H/lock.err"; ok "...the stderr line names the lock" $?

# ---- 8. a second --all on the same area is refused while one runs
add s1; echo slow > "$H/mode-s1"; rm -f "$H/slow-started"
bin/site-run "$A" --all >"$H/bg.out" 2>&1 & BG=$!
for i in $(seq 100); do [ -e "$H/slow-started" ] && break; sleep 0.1; done
add s2; bin/site-run "$A" --all >"$H/second.out" 2>&1; rc=$?
[ $rc = 6 ] && grep -q "another site-run --all is running" "$H/second.out" && [ -f "$S/inbox/s2.md" ]; ok "a second --all while one runs: refused (exit 6), nothing taken" $?
wait $BG; rc=$?
[ $rc = 0 ] && [ "$(jget s1 state)" = done ] && [ "$(jget s2 state)" = done ]; ok "the first --all finishes the queue (s1, then s2 added meanwhile)" $?

# ---- 9. the result reader (lib/claude_result.py): fails closed; patterns only choose which hold
python3 -I - <<'PY'; ok "claude_result: classification and reset parsing" $?
import importlib.util, time
spec = importlib.util.spec_from_file_location("c", "lib/claude_result.py"); c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
now = time.time(); P = lambda out, code=0, err="": c.parse(out, err, code, now)
R = '{"type":"result","subtype":"success",'
cases = [
    (P(R + '"is_error":false,"result":"hi"}').kind, "ok"),
    (P(R + '"is_error":false,"result":"Not logged in, please run /login: quoted"}').kind, "ok"),  # words in a good answer
    (P("").kind, "unknown"), (P("not json", 1).kind, "unknown"),
    (P('{"result":"PASS"}').kind, "unknown"),  # no type: not a result line
    (P(R + '"result":"PASS"}').kind, "api-error"),  # is_error missing: not exactly false (stopped, never a pass)
    (P(R + '"is_error":"false","result":"PASS"}').kind, "api-error"),
    (P(R + '"is_error":false,"result":"PASS"}', 1).kind, "unknown"),  # non-zero exit
    (P('{"type":"result","subtype":"error_max_turns","is_error":false,"result":"PASS"}').kind, "unknown"),  # an error subtype
    (P('{"type":"result","subtype":"error_max_turns","is_error":true,"result":"x"}').kind, "unknown"),  # the agent's own end: held, not retried
    (P('{"type":"result","subtype":"error_during_execution","is_error":false,"result":"PASS"}').kind, "unknown"),
    (P('{"type":"result","is_error":false,"result":"hi"}').kind, "ok"),  # no subtype: allowed
    (P(R + '"is_error":false,"result":"  "}').kind, "unknown"),
    (P(R + '"is_error":true,"api_error_status":429}', 1).kind, "usage-limit"),
    (P(R + '"is_error":true,"result":"You have hit your session limit"}', 1).kind, "usage-limit"),
    (P(R + '"is_error":true,"api_error_status":401}', 1).kind, "needs-login"),
    (P(R + '"is_error":true,"result":"Invalid API key · Fix external API key"}', 1).kind, "needs-login"),
    (P(R + '"is_error":true,"result":"boom"}', 1).kind, "api-error"),
    (P(R + '"is_error":true,"api_error_status":529,"result":"API Error: 529 Overloaded"}', 1).kind, "api-error"),  # an outage
    (P(R + '"is_error":true,"api_error_status":500,"result":"PASS"}', 0).kind, "api-error"),  # PASS text in a failed turn
    (P('noise\n' + R + '"is_error":false,"result":"first"}\n' + R + '"is_error":true,"result":"boom"}').kind, "api-error"),  # the LAST result line
    (P(R + '"is_error":false,"result":"hi","usage":{"input_tokens":1e999,"output_tokens":2}}').tokens, 2),  # inf tokens: not a crash
]
bad = [i for i, (got, want) in enumerate(cases) if got != want]
e = int(now) + 600
r1 = P(R + f'"is_error":true,"api_error":"usage_limit_reached","resets_at":{e}}}', 1).reset
r2 = P(R + f'"is_error":true,"api_error":"usage_limit_reached","rate_limit_info":{{"resetsAt":{e * 1000}}}}}', 1).reset
r3 = P(R + f'"is_error":true,"result":"usage limit reached|{e}"}}', 1).reset
r4 = P(R + '"is_error":true,"result":"usage limit reached|99999999999"}', 1).reset  # absurd: none
past = [P(R + f'"is_error":true,"result":"usage limit reached|{int(now) - s}"}}', 1).reset for s in (3600, 0)]  # past or now: none
past.append(P(R + f'"is_error":true,"api_error":"usage_limit_reached","resets_at":{int(now) - 60}}}', 1).reset)
r5 = P(R + '"is_error":true,"result":"You hit your limit, resets 3pm (Europe/Dublin)"}', 1).reset
t5 = time.localtime(r5) if r5 else None
ok5 = t5 is not None and t5.tm_hour == 15 and t5.tm_min == 0 and now < r5 <= now + 86400
if bad or r1 != e or r2 != e or r3 != e or r4 is not None or not ok5 or past != [None, None, None]:
    raise SystemExit(f"bad cases {bad}, resets {r1} {r2} {r3} {r4} {r5} {past} want {e}")
PY

# ---- 10. items_per_day is optional: a recipe with no budget runs with no cap
git -C "$S/repo" cat-file blob main:factory.md > "$H/f10"
python3 -I - "$H/f10" <<'PY'
import re, sys
p = sys.argv[1]; t = open(p).read(); t2 = re.sub(r"(?m)^budget:\n(  .*\n)+", "", t)
assert t2 != t, "no budget block found"; open(p, "w").write(t2)
PY
put_site_file "$A" "$H/f10"
bin/recipe-check "$A" >/dev/null 2>&1; rc1=$?; add nb1; add nb2; all; rc=$?
[ $rc1 = 0 ] && [ $rc = 0 ] && [ "$(jget nb1 state)" = done ] && [ "$(jget nb2 state)" = done ]; ok "no budget in the recipe: accepted, items run (no cap)" $?

# ---- 11. over budget: the inbox waits (exit 7, nothing taken, no hold, no alert); a past reset in a real run: the back-off
B="$H/areas/budget"; mkdir -p "$B"; printf '# budget\n' > "$B/README.md"; bin/site-new "$B" >/dev/null; approve_new "$B"; bin/factory-install --area "$B" >/dev/null; SB="$B/.factory"
sed_site_file "$B" 's/items_per_day: 5/items_per_day: 1/'
for i in ba bb bc; do src "$i"; bin/site-add "$B" "$H/$i.md" >/dev/null; done
bin/site-run "$B" --all >"$H/b.out" 2>&1; rc=$?
st=$(python3 -I -c "import json,sys;print(json.load(open(sys.argv[1]))['state'])" "$SB/items/ba/journal.json")
[ $rc = 7 ] && [ "$st" = done ] && [ -f "$SB/inbox/bb.md" ] && [ -f "$SB/inbox/bc.md" ] && [ ! -e "$SB/items/bb" ] && [ ! -e "$SB/items/bc" ]; ok "items_per_day 1, three items: one done, two still in inbox/, --all exit 7" $?
grep -q "over budget for today (1 items): the inbox waits; run site-run .* --all tomorrow" "$H/b.out" && ! grep -rq over-budget "$SB/items"; ok "...the message says the inbox waits; no over-budget hold" $?
! grep -qE "b[bc] " "$SB/notify.log" 2>/dev/null; ok "...and no alert for the waiting items" $?
bin/site-run "$B" --all >"$H/b.out" 2>&1; rc=$?
[ $rc = 7 ] && [ -f "$SB/inbox/bb.md" ]; ok "...a second --all the same day: exit 7 again, nothing taken" $?
sed_site_file "$B" 's/items_per_day: 1$/items_per_day: 5/'; mkdir -p "$SB/items/broken"; printf 'not json' > "$SB/items/broken/journal.json"
bin/site-run "$B" >"$H/b.out" 2>&1; rc=$?
[ $rc = 7 ] && [ -f "$SB/inbox/bb.md" ] && grep -q "the count cannot be read" "$H/b.out"; ok "a journal the budget cannot read: the inbox waits (exit 7), not counted as 0" $?
add p1; echo "$(( $(date +%s) - 3600 ))" > "$H/limit-p1"; all; rc=$?
python3 -I - "$S/items/p1/journal.json" <<'PY'; ok "a reset time in the past: held usage-limit with the 60-min back-off, not released at once" $?
import calendar, json, sys, time
d = json.load(open(sys.argv[1])); at = calendar.timegm(time.strptime(d["resume_after"], "%Y-%m-%dT%H:%M:%SZ"))
sys.exit(0 if d["state"] == "held" and d["held_reason"] == "usage-limit" and 3500 < at - time.time() <= 3600 else 1)
PY
[ $rc = 5 ]; ok "...and --all exits 5" $?
bin/site-run "$A" p1 >/dev/null 2>&1  # a person runs it by name: the area is free again

# ---- 12. a kill -9 of --all does not free the queue lock while its child runs (the child holds the lock's file)
add k1; echo slow > "$H/mode-k1"; mv -f "$H/slow-started" "$H/slow-started.8" 2>/dev/null
bin/site-run "$A" --all >"$H/bg.out" 2>&1 & BG=$!
for i in $(seq 100); do [ -e "$H/slow-started" ] && break; sleep 0.1; done
kill -9 "$BG"; wait "$BG" 2>/dev/null
bin/site-run "$A" --all >"$H/second.out" 2>&1; rc=$?
[ $rc = 6 ] && grep -q "another site-run --all is running" "$H/second.out"; ok "--all killed (-9) mid-child: a second --all is refused (exit 6) while the child runs" $?
for i in $(seq 100); do [ "$(jget k1 state)" = done ] && break; sleep 0.1; done
for i in $(seq 50); do all; rc=$?; [ $rc != 6 ] && break; sleep 0.1; done
[ $rc = 0 ] && [ "$(jget k1 state)" = done ]; ok "...once the child ends (k1 done), --all runs again (exit 0)" $?

# ---- 13. a site file changed since its approval (item 27b): one item is held site-file-changed (with an alert), then
# --all takes nothing more (exit 1); --all never releases that item; after the approval the inbox runs and the held
# item runs by name
git -C "$S/repo" cat-file blob main:factory.md | sed 's/  send_backs: 2/  send_backs: 1/' > "$H/f13"; commit_site_file "$A" "$H/f13"
add c1; add c2; : > "$S/notify.log"; all; rc=$?
[ $rc = 1 ] && [ "$(jget c1 state)" = held ] && [ "$(jget c1 held_reason)" = site-file-changed ] && [ -f "$S/inbox/c2.md" ] && [ ! -e "$S/items/c2" ]; ok "changed site file: --all holds one item site-file-changed and takes no other (exit 1)" $?
grep -q "c1 is held site-file-changed: nothing more is taken" "$H/all.out" && grep -q "site-approve .* --site-file" "$H/all.out"; ok "...stderr names the held item and site-approve --site-file" $?
all; rc=$?
[ $rc = 1 ] && [ -f "$S/inbox/c2.md" ] && [ "$(grep -c 'c1 held (site-file-changed)' "$S/notify.log")" = 1 ]; ok "...a second --all: exit 1, nothing taken, the alert sent once" $?
bin/site-approve "$A" --site-file "$(site_sha "$A")" >/dev/null 2>&1; all; rc=$?
[ $rc = 0 ] && [ "$(jget c2 state)" = done ] && [ "$(jget c1 state)" = held ] && [ "$(jget c1 held_reason)" = site-file-changed ]; ok "approved: --all runs the inbox (c2 done) and never releases c1 (still held)" $?
bin/site-run "$A" c1 >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(jget c1 state)" = done ]; ok "...c1 named by a person after the approval: done" $?

[ "$(wc -l < bin/site-run | tr -d ' ')" -le 1030 ]; ok "bin/site-run is at most 1,030 lines" $?
exit $fail
