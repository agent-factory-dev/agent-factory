#!/usr/bin/env bash
# Item 20: the notifier (lib/notify.py, bin/factory-notify). Only kind "log" in a temp home's notify.json: no network.
# held / needs-approval / amber-done / time-limit write one line each, once per item+state; a notifier that
# fails, or a wrong config, never changes the run's exit code; the message holds no title or record text;
# setup never overwrites; the wall check has the rows. Item 20d: Discord, against a fake HTTP server on 127.0.0.1
# (never discord.com). Stub claude; temp AGENT_FACTORY_HOME only.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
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
A="$H/areas/test"; D="$H/areas/dtest"; mkdir -p "$A" "$D"; printf '# test\n' > "$A/README.md"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; ok "site-new test" $?
bin/factory-install >/dev/null && bin/factory-install --area "$A" >/dev/null; ok "factory-install (temp home; and --area)" $?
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
conf() { printf '%s\n' "$1" > "$S/notify.json"; chmod 600 "$S/notify.json"; }
N() { python3 -I - "$ROOT" "$@" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("notify", sys.argv[1] + "/lib/notify.py"); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
exec(sys.argv[2])
PY
}

# ---- no config yet: reported on stderr, the run's exit code is the same
fresh; edit "items_per_day: 5" "items_per_day: 1"; item first; item second; touch -t 202001010000 "$S/inbox/first.md"
bin/site-run "$A" "$S/inbox/first.md" >/dev/null 2>&1; [ $? = 0 ]; ok "setup for budget: first item done" $?
printf '%s\n' '{"kind": "log"}' > "$H/notify.json"; chmod 600 "$H/notify.json"  # a config in the factory home must NOT be used for the site
bin/site-run "$A" "$S/inbox/second.md" >"$H/o0" 2>&1; rc=$?
[ $rc = 1 ] && grep -q "notify: no notifications set up" "$H/o0" && [ "$(grep -c "notify: " "$H/o0")" = 1 ] && [ ! -e "$LOG" ] \
  && grep -q "test: second held (over-budget). Next: factory-dashboard Record: .factory/items/second/runs/second-[0-9A-Za-z-]*\.md$" "$S/notify.log"; ok "no site notify.json (one in the factory home): nothing sent, home config unused, one warning line, alert in the site's own log, exit 1 as before" $?
mv "$H/notify.json" "$H/notify.json.unused"

# ---- held (any reason): one line; a second run of the same state: none
rm -rf "$S/items/second/notified-held.json"; conf '{"kind": "log"}'
fresh; edit "items_per_day: 5" "items_per_day: 1"; item first; item second; touch -t 202001010000 "$S/inbox/first.md"
bin/site-run "$A" "$S/inbox/first.md" >/dev/null 2>&1; : > "$LOG"
bin/site-run "$A" "$S/inbox/second.md" >"$H/o1" 2>&1; rc=$?
[ $rc = 1 ] && [ "$(lines)" = 1 ] && grep -q "test: second held (over-budget). Next: factory-dashboard Record: .factory/items/second/runs/second-[0-9A-Za-z-]*\.md$" "$LOG"; ok "held over-budget: exit 1, exactly one line with the fixed fields, naming the run record" $?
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
[ $rc = 1 ] && [ "$(lines)" = 1 ] && grep -q "test: gated needs-approval (needs-approval). Next: in the area folder: site-approve gated Record: .factory/items/gated/runs/gated-[0-9A-Za-z-]*\.md$" "$LOG"; ok "red merge: one needs-approval line naming the approve command" $?
bin/site-run "$A" gated >/dev/null 2>&1; [ $? = 2 ] && [ "$(lines)" = 1 ]; ok "second run of the same held state: no new line" $?
bin/site-approve "$A" gated >/dev/null; bin/site-run "$A" gated >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(lines)" = 1 ]; ok "approved and merged: done (red) writes no line" $?
fresh; : > "$LOG"; item amber
bin/site-run "$A" "$S/inbox/amber.md" >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(lines)" = 1 ] && grep -q "test: amber amber-done (none). Next: none Record: .factory/items/amber/runs/amber-[0-9A-Za-z-]*\.md$" "$LOG"; ok "amber merge: one amber-done line" $?

# ---- time limit
cat > "$H/slow.sh" <<'SH'
#!/bin/sh
case "$*" in *agent-factory:builder*) echo $$ > "SLOWPID"; exec sleep 47.SLEEPTAG;; esac
printf '%s\n' '{"type":"result","subtype":"success","is_error":false,"result":"ok\n{\"questions\": [], \"kind\": \"Task\"}","usage":{"input_tokens":1}}'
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

# ---- Next: commands work as typed from inside the area folder (no path in any message)
fresh; : > "$LOG"; edit "  merge: amber" "  merge: red"; item nx; bin/site-run "$A" "$S/inbox/nx.md" >/dev/null 2>&1
cmds="$(N 'for st, rs, f in (("needs-approval", "", ""), ("held", "unclear", ""), ("held", "stuck", "journal.json"), ("time-limit", "stuck", "journal.json"), ("unreadable", "", "journal.json")):
    print(n.Event("test", "nx", st, rs, f).next_command())')"
echo "$cmds" | grep -q "$H" && n=1 || n=0; [ $n = 0 ] && [ "$(echo "$cmds" | grep -c "^in the area folder: ")" = 5 ]; ok "Next: every command is 'in the area folder: ...', no absolute path" $?
okc=0
cd "$A"
while IFS= read -r c; do
  c="${c#in the area folder: }"
  case "$c" in
    "read "*) f="${c#read }"; f="${f%%,*}"; [ -f "$f" ] || { [ "${f%/}" != "$f" ] && [ -d "$f" ]; } || { echo "bad read: $c"; okc=1; } ;;
    "edit "*) f="${c#edit }"; f="${f%%,*}"; [ -f "$f" ] || { echo "bad edit: $c"; okc=1; } ;;
  esac
done <<<"$cmds"
cd "$ROOT"
( cd "$A" && "$ROOT/bin/site-approve" nx >"$H/x1" 2>&1 ); rc1=$?
( cd "$A" && "$ROOT/bin/site-drop" nx >"$H/x2" 2>&1 ); rc2=$?
( cd "$A/.factory/items" && "$ROOT/bin/site-run" nx >"$H/x3" 2>&1 ); rc3=$?
[ $okc = 0 ] && [ $rc1 != 2 ] && [ $rc2 != 2 ] && ! grep -q "not an area\|no area holds" "$H/x1" "$H/x2" "$H/x3"; ok "Next: the printed read/edit files exist; site-approve/site-drop/site-run <id> from inside the area find it (no usage or area error)" $?

# ---- a notifier that fails or a wrong config: exit code unchanged
fresh; rm -f "$LOG"; mkdir "$LOG"; edit "  merge: amber" "  merge: red"; item brk
bin/site-run "$A" "$S/inbox/brk.md" >"$H/o5" 2>&1; rc=$?
[ $rc = 1 ] && grep -q '"failed": "IsADirectoryError"' "$S/items/brk/notified.json"; ok "a notifier that raises (notify.log is a folder): exit 1 unchanged, failure kept in the item home" $?
rmdir "$LOG"
for bad in 'not json' '{"kind": "carrier-pigeon"}' '{"kind": "ntfy"}' '{"kind": "discord"}' '{"kind": "discord", "url": "http://discord.com/api/webhooks/1/tok"}'; do
  fresh; conf "$bad"; item cfg; bin/site-run "$A" "$S/inbox/cfg.md" >"$H/o6" 2>&1; rc=$?
  [ $rc = 0 ] && grep -q "site-run: notify:" "$H/o6" && ! grep -q "carrier\|not json" "$H/o6" || { echo "bad: $bad rc=$rc"; false; }; ok "config error ($bad): reported, run exit unchanged" $?
done
fresh; conf '{"kind": "log"}'; chmod 644 "$S/notify.json"; item loose; bin/site-run "$A" "$S/inbox/loose.md" >"$H/o7" 2>&1
grep -q "must be mode 600" "$H/o7"; ok "notify.json readable by others: reported" $?
conf '{"kind": "log"}'

# ---- config_path: the one lookup
N 'import os, pathlib
h = pathlib.Path(os.environ["AGENT_FACTORY_HOME"]); site = pathlib.Path(sys.argv[3])
assert n.config_path(site) == site / "notify.json"
(h / "notify.json").write_text("{}"); assert n.config_path(site) == site / "notify.json"; (h / "notify.json").unlink()
try: n.config_path()
except TypeError: pass
else: raise SystemExit("config_path without a site")' "$S"
ok "config_path: always <area>/.factory/notify.json, never the factory home (no fallback)" $?
grep -rIn "notify.json" bin lib | grep -v "^lib/notify.py\|^lib/area.py\|^bin/factory-notify\|^bin/site-check-wall\|^bin/site-migrate" | grep -v "#" | grep -q . && n=1 || n=0
[ $n = 0 ]; ok "notify.json is named only in lib/notify.py (one parser) and its tools" $?

# ---- factory-notify: setup never overwrites, test sends one generic line
rm -f "$S/notify.json" "$LOG"; bin/factory-notify setup --ntfy "$A" >"$H/s1" 2>&1; rc=$?
mode="$(stat -f %Lp "$S/notify.json")"; cp "$S/notify.json" "$H/notify.before"
[ $rc = 0 ] && [ "$mode" = 600 ] && grep -q "topic: " "$H/s1"; ok "setup: writes mode 600 with a random topic and prints the subscribe line" $?
python3 -I -c "import json,sys; d=json.load(open('$S/notify.json')); assert d['kind']=='ntfy' and len(d['topic'])>=21"; ok "setup: kind ntfy, topic of 128 bits" $?
bin/factory-notify setup --ntfy "$A" >"$H/s2" 2>&1; rc=$?
[ $rc = 1 ] && cmp -s "$S/notify.json" "$H/notify.before" && ! grep -qF -e "$(python3 -I -c "import json;print(json.load(open('$S/notify.json'))['topic'])")" "$H/s2"; ok "setup again: refuses, file unchanged, topic not printed" $?
ln -s "$H/elsewhere" "$H/link.json"; python3 -I -c "
import importlib.util
s = importlib.util.spec_from_file_location('n', '$ROOT/lib/notify.py'); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
try: n.setup('$H/link.json')
except OSError: pass
else: raise SystemExit(1)"; ok "setup refuses a symlink in its place" $?
conf '{"kind": "log"}'; bin/factory-notify test "$A" >"$H/t1" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(lines)" = 1 ] && grep -q "agent-factory: test message. Nothing to do.$" "$LOG"; ok "factory-notify test: one generic line" $?
bin/factory-notify bogus >/dev/null 2>&1; [ $? = 2 ]; ok "factory-notify: bad use exits 2" $?

# ---- Discord (20d): validator, send against a fake server, setup from stdin
WH="https://discord.com/api/webhooks/123456789012345678/abcDEF_ghi-JKL0123456789"
N 'ok = n.discord_url_ok
good = ["https://discord.com/api/webhooks/1/abc_-D", "https://discordapp.com/api/webhooks/123/tok-en_9"]
bad = ["http://discord.com/api/webhooks/1/abc", "https://example.com/api/webhooks/1/abc", "https://discord.com.evil.org/api/webhooks/1/abc",
       "https://evil.org/https://discord.com/api/webhooks/1/abc", "https://discord.com/api/webhooks/x/abc", "https://discord.com/api/webhooks/1/",
       "https://discord.com/api/other/1/abc", "https://discord.com/api/webhooks/1/abc/extra", "https://discord.com/api/webhooks/1/abc?x=1",
       "https://discord.com/api/webhooks/1/abc#f", "https://discord.com:8443/api/webhooks/1/abc", "https://user@discord.com/api/webhooks/1/abc",
       "https://discord.com/api/webhooks/1/abc\n", "http://127.0.0.1:9/api/webhooks/1/abc", "https://ntfy.sh/", "", None, 5]
assert all(ok(u) for u in good) and not any(ok(u) for u in bad), [u for u in bad if ok(u)]'
ok "discord_url_ok: only https discord.com / discordapp.com /api/webhooks/<digits>/<token>" $?
N 'import http.server, json, threading, time, os, sys
seen = []
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        seen.append((self.path, dict(self.headers), body))
        if self.path == "/slow": time.sleep(8)
        if self.path == "/redir": self.send_response(302); self.send_header("Location", "/ok"); self.end_headers(); return
        self.send_response({"/429": 429, "/500": 500}.get(self.path, 204)); self.end_headers()
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % srv.server_port
ev = n.Event("test", "second", "held", "stuck", "journal.json")
n.post_discord(base + "/ok", ev.text())
path, hd, body = seen[-1]
d = json.loads(body); assert d == {"content": ev.text(), "allowed_mentions": {"parse": []}}, d
assert hd["Content-Type"] == "application/json" and path == "/ok", hd
e2 = n.Event("@everyone", "<@123>", "held", "@here ping"); n.post_discord(base + "/ok", e2.text())
b2 = seen[-1][2].decode(); assert "@everyone" not in b2 and "<@" not in b2 and "@here" not in b2, b2
assert json.loads(b2)["allowed_mentions"] == {"parse": []}
for code in ("429", "500", "redir"):
    try: n.post_discord(base + "/" + code, "x")
    except OSError as e:
        assert str(e) == "discord push failed: HTTP " + {"429": "429", "500": "500", "redir": "302"}[code], str(e); assert base not in str(e)
    else: raise SystemExit("no error for " + code)
t0 = time.time()
try: n.post_discord(base + "/slow", "x", timeout=1)
except OSError as e: assert str(e).startswith("discord push failed: ") and "127.0.0.1" not in str(e), str(e)
else: raise SystemExit("no timeout")
assert time.time() - t0 < 4
try: n.post_discord("http://127.0.0.1:1/x", "x")
except OSError as e: assert str(e) == "discord push failed: URLError", str(e)
import contextlib, io, pathlib
site = pathlib.Path(sys.argv[5]); ih = pathlib.Path(sys.argv[3]); ih.mkdir(exist_ok=True)
cfg = site / "notify.json"; cfg.write_text(json.dumps({"kind": "discord", "url": sys.argv[4]})); cfg.chmod(0o600)
for code, mark in (("429", "sending"), ("500", "sending"), ("ok", "sent")):
    for f in ih.glob("notified*"): f.unlink()
    n.notifier = lambda c, code=code: n.DiscordNotifier(base + "/" + code)
    err = io.StringIO()
    with contextlib.redirect_stderr(err): r = n.tell(site, ih, "test", "second", "held", "stuck")
    m = json.loads((ih / "notified.json").read_text()); assert r is None and m["status"] == mark, m
    if mark == "sending": assert m["failed"] == "OSError", m
    assert "abcDEF" not in json.dumps(m) + err.getvalue()
n.notifier = lambda c: n.DiscordNotifier(base + "/slow"); n.TIMEOUT = 1
for f in ih.glob("notified*"): f.unlink()
t0 = time.time(); n.tell(site, ih, "test", "second", "held", "stuck"); assert time.time() - t0 < 4
assert json.loads((ih / "notified.json").read_text())["status"] == "sending"' "$H/dih" "$WH" "$S"
ok "discord send vs a fake server (127.0.0.1): fixed body, allowed_mentions empty, headers; 429/500/redirect/timeout by type; tell() exit unchanged; no URL in marker or stderr" $?
conf '{"kind": "log"}'; rm -f "$S/notify.json"
printf '%s\n' "$WH" | bin/factory-notify setup "$A" >"$H/d1" 2>&1; rc=$?
mode="$(stat -f %Lp "$S/notify.json")"; cp "$S/notify.json" "$H/notify.dbefore"
[ $rc = 0 ] && [ "$mode" = 600 ] && ! grep -q "abcDEF" "$H/d1" && python3 -I -c "import json; d=json.load(open('$S/notify.json')); assert d=={'kind':'discord','url':'$WH'}"; ok "setup (default discord): URL read from stdin, mode 600, file holds it, output does not" $?
printf '%s\n' "https://discord.com/api/webhooks/9/other" | bin/factory-notify setup --discord "$A" >"$H/d2" 2>&1; rc=$?
[ $rc = 1 ] && cmp -s "$S/notify.json" "$H/notify.dbefore" && ! grep -q "abcDEF\|other" "$H/d2"; ok "setup again: refuses, file unchanged, URL not printed" $?
rm -f "$S/notify.json"; ln -s "$H/elsewhere" "$S/notify.json"
printf '%s\n' "$WH" | bin/factory-notify setup "$A" >"$H/d3" 2>&1; rc=$?
[ $rc = 1 ] && [ ! -e "$H/elsewhere" ] && [ -L "$S/notify.json" ]; ok "setup refuses a symlink (even a dangling one) in its place, writes nothing through it" $?
rm -f "$S/notify.json"
python3 -I -c "
import importlib.util, os
s = importlib.util.spec_from_file_location('n', '$ROOT/lib/notify.py'); n = importlib.util.module_from_spec(s); s.loader.exec_module(n)
os.symlink('$H/elsewhere2', '$H/link2.json')
try: n.setup_discord('$WH', '$H/link2.json')
except OSError: pass
else: raise SystemExit(1)
assert not os.path.exists('$H/elsewhere2')"; ok "setup_discord: O_EXCL|O_NOFOLLOW refuses a symlink" $?
for u in "http://discord.com/api/webhooks/1/abcdefg" "https://example.com/api/webhooks/1/SECRETTOK" ""; do
  printf '%s\n' "$u" | bin/factory-notify setup "$A" >"$H/d4" 2>&1; rc=$?
  [ $rc = 1 ] && [ ! -e "$S/notify.json" ] && ! grep -q "abcdefg\|SECRETTOK" "$H/d4"; ok "setup refuses a bad address ('${u:0:12}'): nothing written, not echoed" $?
done
bin/factory-notify setup "$WH" >"$H/d5" 2>&1; [ $? != 0 ] && [ ! -e "$S/notify.json" ] && ! grep -q abcDEF "$H/d5"; ok "setup never takes the URL as an argument (refused, not echoed)" $?
conf '{"kind": "log"}'

# ---- wall check rows
bin/site-check-wall --static "$A" > "$H/w" 2>&1
grep -q "| Notify topic .*| blocked |" "$H/w" && grep -q "| ntfy reachable from a session .*| blocked |" "$H/w"; ok "wall check: Notify topic and ntfy reachable from a session are blocked" $?
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); h = d["sandbox"]["filesystem"]["denyRead"]
d["sandbox"]["filesystem"]["denyRead"] = [x for x in h if x.endswith("/repo")]
json.dump(d, open(p, "w"))
PY
bin/site-check-wall --static "$A" 2>&1 | grep -q "| Notify topic .*| OPEN: .*under no sandbox.filesystem.denyRead"; ok "wall check: Notify topic OPEN when the site folder leaves denyRead" $?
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
bin/site-new "$D" >/dev/null 2>&1  # a fresh site: site-new only adds missing rules, it does not reset edited ones
bin/site-check-wall --static "$D" 2>&1 | grep -q "| Discord reachable from a session .*| blocked |"; ok "wall check: Discord reachable from a session is blocked (no network from a shell)" $?
python3 -I - "$D/.factory/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["permissions"]["deny"] = [x for x in d["permissions"]["deny"] if "discord" not in x]
json.dump(d, open(p, "w"))
PY
bin/site-check-wall --static "$D" 2>&1 | grep -q "| Discord reachable from a session .*| OPEN: .*lacks 'WebFetch(domain:discord.com)'"; ok "wall check: Discord row OPEN when its deny rules are gone" $?
bin/site-new "$D" >/dev/null 2>&1
python3 -I - "$D/.factory/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["sandbox"]["network"] = {"allowedDomains": ["discord.com"]}; json.dump(d, open(p, "w"))
PY
bin/site-check-wall --static "$D" 2>&1 | grep "| Discord reachable from a session" | grep -q "OPEN: .*sandbox.network is set"; ok "wall check: Discord row OPEN when the sandbox allows a network host" $?
bin/site-new "$D" >/dev/null 2>&1
python3 -I - "$ROOT" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
assert not w.ntfy_problems({"permissions": {"deny": w.NTFY_DENY}, "sandbox": {"enabled": True, "allowUnsandboxedCommands": False}}, w.builder_allowed("/x/work"), w.checker_allowed("/x/work"))
assert w.ntfy_problems({"permissions": {"deny": w.NTFY_DENY}, "sandbox": {"enabled": True, "allowUnsandboxedCommands": False}}, "Read,WebFetch", "Bash(curl *)")
assert w.ntfy_problems({"permissions": {"deny": w.NTFY_DENY}}, "Read", "Read"), "the string rules alone must not pass"
PY
ok "the builder's and checker's allow lists open no fetch or curl" $?
exit $fail
