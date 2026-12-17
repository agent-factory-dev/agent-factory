#!/usr/bin/env bash
# Item 20: the notifier (lib/notify.py, bin/factory-notify). Only kind "log" in a temp home's notify.json: no network.
# held / needs-approval / amber-done / time-limit write one line each, once per item+state; a notifier that
# fails, or a wrong config, never changes the run's exit code; the message holds no title or record text;
# setup never overwrites; the wall check has the two rows. Stub claude; temp AGENT_FACTORY_HOME only.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
H="$AGENT_FACTORY_HOME"
export FACTORY_STUB=1
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$H/claude-stub"
unset FACTORY_STUB_CHECKER
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
A="$H/areas/test"; mkdir -p "$A"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; ok "site-new test" $?
bin/factory-install >/dev/null; ok "factory-install (temp home)" $?
S="$A/.factory"; LOG="$H/notify.log"
_sfgit "$A" cat-file blob main:factory.md > "$H/recipe.good"
item() { sed "s/^# .*/# $1/" tests/fixtures/item-clear.md > "$S/inbox/$1.md"; }
fresh() { put_site_file "$A" "$H/recipe.good"; mv "$S/items" "$(mktemp -d "$H/old-items.XXXXXX")/"; mkdir "$S/items"; }
edit() { _sfgit "$A" cat-file blob main:factory.md > "$H/edit.md"; python3 -I - "$H/edit.md" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1:]
t = open(p).read(); assert old in t, old
open(p, "w").write(t.replace(old, new, 1))
PY
put_site_file "$A" "$H/edit.md"
}
lines() { if [ -f "$LOG" ]; then grep -c . "$LOG"; else echo 0; fi; }
conf() { printf '%s\n' "$1" > "$S/notify.json"; chmod 600 "$S/notify.json"; }   # the area's own hook
confh() { printf '%s\n' "$1" > "$H/notify.json"; chmod 600 "$H/notify.json"; }  # factory-notify's (home) config
N() { python3 -I - "$ROOT" "$@" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
exec(sys.argv[2])
PY
}

# ---- no config yet: reported on stderr, the run's exit code is the same
fresh; edit "items_per_day: 5" "items_per_day: 1"; item first; item second; touch -t 202001010000 "$S/inbox/first.md"
bin/site-run "$A" "$S/inbox/first.md" >/dev/null 2>&1; [ $? = 0 ]; ok "setup for budget: first item done" $?
bin/site-run "$A" second >"$H/o0" 2>&1; bin/site-run "$A" "$S/inbox/second.md" >"$H/o0" 2>&1; rc=$?
[ $rc = 1 ] && grep -q "notify: no notifications set up" "$H/o0" && [ ! -e "$LOG" ]; ok "no notify.json: held exit 1 as before, the problem is reported, nothing in the home's notify.log" $?
[ "$(grep -c "test: second held (over-budget)" "$S/notify.log")" = 1 ]; ok "no notify.json: the alert is one line in <area>/.factory/notify.log" $?

# ---- held (any reason): one line; a second run of the same state: none
rm -rf "$S/items/second/notified-held.json"; conf '{"kind": "log"}'
fresh; edit "items_per_day: 5" "items_per_day: 1"; item first; item second; touch -t 202001010000 "$S/inbox/first.md"
bin/site-run "$A" "$S/inbox/first.md" >/dev/null 2>&1; : > "$LOG"
bin/site-run "$A" "$S/inbox/second.md" >"$H/o1" 2>&1; rc=$?
[ $rc = 1 ] && [ "$(lines)" = 1 ] && grep -q "test: second held (over-budget). Next: factory-dashboard$" "$LOG"; ok "held over-budget: exit 1, exactly one line with the fixed fields" $?
N 'import os; r = n.tell(sys.argv[3], sys.argv[4], "test", "second", "held", "over-budget"); assert r is None' "$S" "$S/items/second"
[ "$(lines)" = 1 ]; ok "the same item and state again: no second line" $?
# two runs at once: one line
N '
import threading
out = []
ts = [threading.Thread(target=lambda: n.tell(sys.argv[3], sys.argv[4], "test", "second", "needs-approval", "needs-approval")) for _ in range(8)]
[t.start() for t in ts]; [t.join() for t in ts]' "$S" "$S/items/second"
[ "$(lines)" = 2 ]; ok "eight tells at once for one item and state: exactly one line" $?

# ---- the key holds the reason; a kill mid-send is sent again; clear() lets the same state be told again
: > "$LOG"; mkdir -p "$H/ih"
N 'import json, os, pathlib
ih = sys.argv[3]; tell = lambda s, r: n.tell(sys.argv[4], ih, "test", "kq", s, r)
tell("held", "unclear"); tell("held", "unclear"); tell("held", "stuck"); tell("held", "stuck")' "$H/ih" "$S"
[ "$(lines)" = 2 ] && grep -q "kq held (unclear)" "$LOG" && grep -q "kq held (stuck)" "$LOG"; ok "held again later for a new reason: a second message; same reason: none" $?
: > "$LOG"; echo '{"key": "held:stuck", "status": "sending", "time": "2020-01-01T00:00:00Z"}' > "$H/ih/notified.json"
N 'n.tell(sys.argv[4], sys.argv[3], "test", "kq", "held", "stuck")' "$H/ih" "$S"
[ "$(lines)" = 1 ] && grep -q '"status": "sent"' "$H/ih/notified.json"; ok "killed between mark and send (marker says sending): sent on the next call" $?
N 'n.tell(sys.argv[4], sys.argv[3], "test", "kq", "held", "stuck")' "$H/ih" "$S"
[ "$(lines)" = 1 ]; ok "...and not again once it says sent" $?
N 'n.clear(sys.argv[3]); n.tell(sys.argv[4], sys.argv[3], "test", "kq", "held", "stuck")' "$H/ih" "$S"
[ "$(lines)" = 2 ] && ls "$H/ih" | grep -q "^notified-cleared-"; ok "item moved on (clear archives the marker): the same state is told again, nothing deleted" $?
N 'import fcntl, os
fd = os.open(sys.argv[3] + "/notified.lock", os.O_RDWR | os.O_CREAT); fcntl.flock(fd, fcntl.LOCK_EX)
n.clear(sys.argv[3]); n.tell(sys.argv[4], sys.argv[3], "test", "kq", "held", "stuck")' "$H/ih" "$S"
[ "$(lines)" = 2 ]; ok "another teller holds the lock: no second message from this one" $?
# a rerun of a held item (resumed after approval) clears the marker, so it can be told again
: > "$LOG"; fresh; edit "  merge: amber" "  merge: red"; item again
bin/site-run "$A" "$S/inbox/again.md" >/dev/null 2>&1; bin/site-approve "$A" again >/dev/null; bin/site-run "$A" again >/dev/null 2>&1
ls "$S/items/again/" | grep -q "^notified-cleared-"; ok "site-run on a held item archives its marker when it runs again" $?

# ---- needs-approval and amber, then approval writes no new line
fresh; : > "$LOG"; edit "  merge: amber" "  merge: red"; item gated
bin/site-run "$A" "$S/inbox/gated.md" >/dev/null 2>&1; rc=$?
[ $rc = 1 ] && [ "$(lines)" = 1 ] && grep -q "test: gated needs-approval (needs-approval). Next: site-approve test gated$" "$LOG"; ok "red merge: one needs-approval line naming the approve command" $?
bin/site-run "$A" gated >/dev/null 2>&1; [ $? = 2 ] && [ "$(lines)" = 1 ]; ok "second run of the same held state: no new line" $?
bin/site-approve "$A" gated >/dev/null; bin/site-run "$A" gated >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(lines)" = 1 ]; ok "approved and merged: done (red) writes no line" $?
fresh; : > "$LOG"; item amber
bin/site-run "$A" "$S/inbox/amber.md" >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(lines)" = 1 ] && grep -q "test: amber amber-done (none). Next: none$" "$LOG"; ok "amber merge: one amber-done line" $?

# ---- time limit
cat > "$H/slow.sh" <<'SH'
#!/bin/sh
case "$*" in *agent-factory:builder*) echo $$ > "SLOWPID"; exec sleep 47.SLEEPTAG;; esac
printf '%s\n' '{"type":"result","is_error":false,"result":"ok\n{\"questions\": [], \"kind\": \"Task\"}","usage":{"input_tokens":1}}'
SH
T47="$$$RANDOM"; sed -i "" -e "s/SLEEPTAG/$T47/" -e "s|SLOWPID|$H/slow.pid|" "$H/slow.sh"; chmod +x "$H/slow.sh"; tests/make-stub-claude.sh "$H/claude-slow" "$H/slow.sh"
fresh; : > "$LOG"; edit "  finish: local-merge" $'  finish: local-merge\n  stage_minutes.building: 0.05'; item slow
(unset FACTORY_STUB; FACTORY_CLAUDE="$H/claude-slow" bin/site-run "$A" "$S/inbox/slow.md" >/dev/null 2>&1); rc=$?
[ $rc = 1 ] && [ "$(lines)" = 1 ] && grep -q "test: slow time-limit (stuck)" "$LOG"; ok "a stage over its time limit: one time-limit line, exit 1" $?
P47="$(cat "$H/slow.pid" 2>/dev/null)"; [ -n "$P47" ] && ps -o command= -p "$P47" | grep -q "sleep 47.$T47" && kill -9 "$P47"  # only the pid it recorded
fresh  # the 3 s limit must not leak into the slower tests

# ---- no title or record text in a message
fresh; : > "$LOG"; edit "  merge: amber" "  merge: red"; item zebra
sed -i "" "s/^# zebra/# ZEBRA-DISTINCTIVE-TITLE-7731/" "$S/inbox/zebra.md"; printf '\nBODYTEXT-QUOKKA-4419\n' >> "$S/inbox/zebra.md"
bin/site-run "$A" "$S/inbox/zebra.md" >/dev/null 2>&1
[ "$(lines)" = 1 ] && ! grep -q "ZEBRA\|QUOKKA\|DISTINCTIVE" "$LOG" && grep -q "^[0-9TZ:-]* test: zebra needs-approval" "$LOG"; ok "message holds no item title or record text (grep the log)" $?
N 'e = n.Event("s\nx", "../etc/passwd", "held", "evil reason, with text"); t = e.text(); assert t == "?: ? held (none). Next: factory-dashboard", t
e = n.Event("a-site", "item_1", "bogus", "stuck"); assert e.text().startswith("a-site: item_1 ? (stuck)"), e.text()'
ok "names, reason and state that do not look right become ? / none" $?

# ---- a notifier that fails or a wrong config: exit code unchanged
fresh; rm -f "$LOG"; mkdir "$LOG"; edit "  merge: amber" "  merge: red"; item brk
bin/site-run "$A" "$S/inbox/brk.md" >"$H/o5" 2>&1; rc=$?
[ $rc = 1 ] && grep -q '"failed": "IsADirectoryError"' "$S/items/brk/notified.json"; ok "a notifier that raises (notify.log is a folder): exit 1 unchanged, failure kept in the item home" $?
rmdir "$LOG"
for bad in 'not json' '{"kind": "carrier-pigeon"}' '{"kind": "ntfy"}'; do
  fresh; conf "$bad"; item cfg; bin/site-run "$A" "$S/inbox/cfg.md" >"$H/o6" 2>&1; rc=$?
  [ $rc = 0 ] && grep -q "site-run: notify:" "$H/o6" && ! grep -q "carrier\|not json" "$H/o6" || { echo "bad: $bad rc=$rc"; false; }; ok "config error ($bad): reported, run exit unchanged" $?
done
fresh; conf '{"kind": "log"}'; chmod 644 "$S/notify.json"; item loose; bin/site-run "$A" "$S/inbox/loose.md" >"$H/o7" 2>&1
grep -q "must be mode 600" "$H/o7"; ok "notify.json readable by others: reported" $?
conf '{"kind": "log"}'

# ---- config_path: the one lookup
N 'import os, pathlib
h = pathlib.Path(os.environ["AGENT_FACTORY_HOME"]); site = pathlib.Path(sys.argv[3])
assert n.config_path(site) == site / "notify.json"          # always the area own file, even when there is none
(h / "notify.json").write_text("{}"); assert n.config_path(site) == site / "notify.json"   # no fallback to the home file
(site / "notify.json").write_text("{}"); assert n.config_path(site) == site / "notify.json"; (site / "notify.json").unlink()
(h / "notify.json").unlink()
assert n.config_path() == h / "notify.json"' "$S"
ok "config_path: always <site_dir>/notify.json (no fallback to the home's); no site_dir: \$AGENT_FACTORY_HOME/notify.json" $?
grep -rIn "notify.json" bin lib | grep -v "^lib/notify.py\|^lib/area.py\|^bin/factory-notify\|^bin/site-check-wall" | grep -v "#" | grep -q . && n=1 || n=0
[ $n = 0 ]; ok "notify.json is named only in lib/notify.py (one parser), lib/area.py (the area's no-hook fallback) and the notify tools" $?

# ---- factory-notify: setup never overwrites, test sends one generic line
rm -f "$H/notify.json" "$LOG"; bin/factory-notify setup >"$H/s1" 2>&1; rc=$?
mode="$(stat -f %Lp "$H/notify.json")"; cp "$H/notify.json" "$H/notify.before"
[ $rc = 0 ] && [ "$mode" = 600 ] && grep -q "topic: " "$H/s1"; ok "setup: writes mode 600 with a random topic and prints the subscribe line" $?
python3 -I -c "import json,sys; d=json.load(open('$H/notify.json')); assert d['kind']=='ntfy' and len(d['topic'])>=21"; ok "setup: kind ntfy, topic of 128 bits" $?
bin/factory-notify setup >"$H/s2" 2>&1; rc=$?
[ $rc = 1 ] && cmp -s "$H/notify.json" "$H/notify.before" && ! grep -qF "$(python3 -I -c "import json;print(json.load(open('$H/notify.json'))['topic'])")" "$H/s2"; ok "setup again: refuses, file unchanged, topic not printed" $?
ln -s "$H/elsewhere" "$H/link.json"; python3 -I -c "
import importlib.util
s = importlib.util.spec_from_file_location('n', '$ROOT/lib/notify.py'); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
try: n.setup('$H/link.json')
except OSError: pass
else: raise SystemExit(1)"; ok "setup refuses a symlink in its place" $?
confh '{"kind": "log"}'; bin/factory-notify test >"$H/t1" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(lines)" = 1 ] && grep -q "agent-factory: test message. Nothing to do.$" "$LOG"; ok "factory-notify test: one generic line" $?
bin/factory-notify bogus >/dev/null 2>&1; [ $? = 2 ]; ok "factory-notify: bad use exits 2" $?

# ---- wall check rows
bin/site-check-wall --static "$A" > "$H/w" 2>&1
grep -q "| Notify topic .*| blocked |" "$H/w" && grep -q "| ntfy reachable from a session .*| blocked |" "$H/w"; ok "wall check: Notify topic and ntfy reachable from a session are blocked" $?
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); h = d["sandbox"]["filesystem"]["denyRead"]
d["sandbox"]["filesystem"]["denyRead"] = [x for x in h if x.endswith("/repo")]  # no factory home, no area folder
json.dump(d, open(p, "w"))
PY
bin/site-check-wall --static "$A" 2>&1 | grep -q "| Notify topic .*| OPEN: .*under no sandbox.filesystem.denyRead"; ok "wall check: Notify topic OPEN when the area folder and factory home leave denyRead" $?
bin/site-new "$A" >/dev/null 2>&1
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["permissions"]["deny"] = [x for x in d["permissions"]["deny"] if "ntfy" not in x]
json.dump(d, open(p, "w"))
PY
bin/site-check-wall --static "$A" 2>&1 | grep -q "| ntfy reachable from a session .*| OPEN: .*lacks 'WebFetch(domain:ntfy.sh)'"; ok "wall check: ntfy row OPEN when the deny rules are gone" $?
for case in 'd["sandbox"]["network"] = {"allowedDomains": ["ntfy.sh"]}|sandbox.network is set' 'd["sandbox"]["enabled"] = False|sandbox.enabled is not true' 'd["sandbox"]["allowUnsandboxedCommands"] = True|allowUnsandboxedCommands is not false' 'd["sandbox"]["network"] = {"allowedDomains": ["10.0.0.1"]}|sandbox.network is set'; do
  bin/site-new "$A" >/dev/null 2>&1
  python3 -I - "$S/config/settings.json" "${case%%|*}" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); exec(sys.argv[2]); json.dump(d, open(p, "w"))
PY
  bin/site-check-wall --static "$A" 2>&1 | grep "| ntfy reachable from a session" | grep -q "OPEN: .*${case##*|}"; ok "ntfy row OPEN: ${case%%|*}" $?
done
bin/site-new "$A" >/dev/null 2>&1
python3 -I - "$ROOT" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
assert not w.ntfy_problems({"permissions": {"deny": w.NTFY_DENY}, "sandbox": {"enabled": True, "allowUnsandboxedCommands": False}}, w.builder_allowed("/x/work"), w.checker_allowed("/x/work"))
assert w.ntfy_problems({"permissions": {"deny": w.NTFY_DENY}, "sandbox": {"enabled": True, "allowUnsandboxedCommands": False}}, "Read,WebFetch", "Bash(curl *)")
assert w.ntfy_problems({"permissions": {"deny": w.NTFY_DENY}}, "Read", "Read"), "the string rules alone must not pass"
PY
ok "the builder's and checker's allow lists open no fetch or curl" $?
exit $fail
