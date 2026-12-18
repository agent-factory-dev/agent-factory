#!/usr/bin/env bash
# Item 23d: the Discord board (lib/board.py). Against a fake webhook server on 127.0.0.1 only: never discord.com.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
H="$AGENT_FACTORY_HOME"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
for n in one two three four five; do mkdir -p "$H/areas/$n"; printf '# %s\n' "$n" > "$H/areas/$n/README.md"; bin/site-new "$H/areas/$n" >/dev/null; ok "site-new $n" $?; done
python3 -I - "$ROOT" "$H" <<'PY'
import contextlib, http.server, importlib.util, io, json, os, socket, sys, threading, time
root, home = sys.argv[1], sys.argv[2]
def load(name):
    s = importlib.util.spec_from_file_location(name, f"{root}/lib/{name}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
board, journal, notify = load("board"), load("journal"), load("notify")
res = []
def ok(msg, cond):
    res.append((msg, bool(cond))); print(("ok   " if cond else "FAIL ") + msg)

seen, dead = [], set()   # (method, path, body)
class H(http.server.BaseHTTPRequestHandler):
    def _do(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        seen.append((self.command, self.path, body))
        if "/slow" in self.path:
            time.sleep(0.6)
        if "/fail" in self.path:
            self.send_response(500); self.end_headers(); return
        if self.command == "PATCH":
            mid = self.path.split("/messages/")[1]
            if mid in dead:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}"); return
        if "/fail" in self.path:
            self.send_response(500); self.end_headers(); return
        n = sum(1 for m, p, b in seen if m == "POST" and p.split("/")[1] == self.path.split("/")[1]) 
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"id": str(1000 * (1 + int(self.path.split("/")[1][1:])) + n)}).encode())
    do_POST = do_PATCH = _do
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"

def area(n): return f"{home}/areas/{n}/.factory"
def item(n, name, **j):
    d = f"{area(n)}/items/{name}"; os.makedirs(d, exist_ok=True)
    journal.save(d, {"item": name, "state": "running", "stage": "queued", **j})
SECRET = "SECRETTOKEN-9931"
u1, u2 = f"{base}/a1/{SECRET}", f"{base}/a2/{SECRET}2"
T = 1000.0
def go(n, u, t, **kw):
    err = io.StringIO()
    with contextlib.redirect_stderr(err): r = board.refresh(area(n), url=u, now=t, **kw)
    return r, err.getvalue()

open(f"{area('one')}/inbox/waiting.md", "w").write("# TITLE-ZEBRA-5521\nBODY-QUOKKA-7788\n")
item("one", "build1", stage="building")
r, _ = go("one", u1, T)
ok("first refresh posts the board once", r == "posted" and [m for m, *_ in seen] == ["POST"] and seen[0][1].endswith("?wait=true"))
mid = json.load(open(f"{area('one')}/board.json"))["message_id"]
ok("message id kept in <area>/.factory/board.json (mode 600), no address in it", oct(os.stat(f"{area('one')}/board.json").st_mode & 0o777) == "0o600" and "a1" not in open(f"{area('one')}/board.json").read() and mid.isdigit())
txt = seen[0][2]["content"]
ok("lanes: Queued (inbox), Building, Checking, Held, Done", all(w in txt for w in ("Queued: waiting", "Building: build1", "Checking: -", "Held: -", "Done: -")))
ok("allowed_mentions empty", seen[0][2]["allowed_mentions"] == {"parse": []})
n0 = len(seen)
r, _ = go("one", u1, T + 1)
ok("unchanged board: nothing sent", r == "same" and len(seen) == n0)
item("one", "build1", stage="checking-work")
r, _ = go("one", u1, T + 2, min_seconds=15)
ok("stage change inside the rate limit: nothing sent", r == "limited" and len(seen) == n0)
r, _ = go("one", u1, T + 20, min_seconds=15)
ok("stage change after the limit: edited in place (PATCH to the stored id), not re-posted", r == "edited" and seen[-1][0] == "PATCH" and seen[-1][1].endswith(f"/messages/{mid}") and [m for m, *_ in seen].count("POST") == 1 and "Checking: build1" in seen[-1][2]["content"])
item("one", "build1", state="held", stage="held", held_reason="stuck")
item("one", "gate", state="held", stage="held", held_reason="needs-approval")
item("one", "fin", state="done", stage="done", ended="2026-12-17T10:00:00Z")
item("one", "fin2", state="done", stage="done", ended="2026-12-17T11:00:00Z")
r, _ = go("one", u1, T + 40)
c = seen[-1][2]["content"]
ok("held rows: id, reason, next command in the area-folder form; done newest first", r == "edited" and "build1 (stuck): in the area folder: " in c and "site-approve gate" in c and "Done: fin2, fin" in c)
ok("no title or record text, no home path in any body", not any(w in json.dumps(b) for _, _, b in seen for w in ("ZEBRA", "QUOKKA", home)))
dead.add(mid); n_post = [m for m, *_ in seen].count("POST")
item("one", "late", stage="building")
r, _ = go("one", u1, T + 60)
mid2 = json.load(open(f"{area('one')}/board.json"))["message_id"]
ok("deleted board message (404): a new one is posted and its id stored", r == "posted" and [m for m, *_ in seen].count("POST") == n_post + 1 and mid2 != mid)
r, _ = go("one", u1, T + 61); r2, _ = go("one", u1, T + 90)
ok("and the new one is edited from then on", r in ("same", "limited") and r2 in ("same", "edited"))
item("two", "other", stage="building")
r, _ = go("two", u2, T)
b2 = json.load(open(f"{area('two')}/board.json"))["message_id"]
ok("a second area: its own webhook, its own message, nothing shared", r == "posted" and b2 != mid2 and seen[-1][1].startswith("/a2/") and "other" in seen[-1][2]["content"] and "build1" not in seen[-1][2]["content"])
ok("the first area's board is unchanged by the second", json.load(open(f"{area('one')}/board.json"))["message_id"] == mid2)
# failures: by type only, never the address, never raises
item("two", "more", stage="building")
r, err = go("two", f"{base}/a2/fail/{SECRET}", T + 100)
ok("a failing server: reported by error type, no address, exit unaffected", r == "failed" and "OSError" in err and SECRET not in err and SECRET not in open(f"{area('two')}/board.json").read())
r, err = go("two", "http://127.0.0.1:1/x/tok", T + 200)
ok("an unreachable server: failed quietly by type", r == "failed" and "tok" not in err)
# no hook / other kind: nothing
ok("no notify.json: board off", board.refresh(area("one")) == "off")
open(f"{area('one')}/notify.json", "w").write('{"kind": "log"}'); os.chmod(f"{area('one')}/notify.json", 0o600)
ok("a log hook: board off", board.refresh(area("one")) == "off")
ok("refresh_board never raises (bad folder)", notify.refresh_board("/nonexistent/x") is None)
# send-back 1, finding 1: a change skipped by the limit is marked dirty and shown by the end-of-run refresh
item("four", "x1", stage="building")
r, _ = board.refresh(area("four"), url=f"{base}/a4/{SECRET}"), None
ok("four: posted", r == "posted")
item("four", "x1", stage="checking-work")
r = board.refresh(area("four"), url=f"{base}/a4/{SECRET}", min_seconds=2)
ok("a change inside the window is skipped and marked dirty", r == "limited" and board.is_dirty(area("four")) and not any(m == "PATCH" for m, p, _ in seen if p.startswith("/a4/")))
item("four", "x1", state="done", stage="done", ended="2026-12-17T12:00:00Z")
t0 = time.time()
r = board.refresh(area("four"), url=f"{base}/a4/{SECRET}", min_seconds=2, final=True)
last = [b for m, p, b in seen if p.startswith("/a4/") and m == "PATCH"][-1]["content"]
ok("end of run: waits out the window (bounded), then the board matches the final state", r == "edited" and time.time() - t0 < 3.5 and "Done: x1" in last and "Checking: -" in last and not board.is_dirty(area("four")))
ok("and nothing more is sent afterwards", board.refresh(area("four"), url=f"{base}/a4/{SECRET}", min_seconds=2, final=True) == "same")

# finding 2: simultaneous refreshes post once
item("three", "c1", stage="building")
out = []
ts = [threading.Thread(target=lambda: out.append(board.refresh(area("three"), url=f"{base}/a3/slow/{SECRET}"))) for _ in range(3)]
[t.start() for t in ts]; [t.join() for t in ts]
posts = [1 for m, p, _ in seen if m == "POST" and p.startswith("/a3/slow/")]
ok("3 simultaneous refreshes, no board.json: exactly one POST", len(posts) == 1 and sorted(out).count("posted") == 1 and out.count("limited") == 2)
ok("no temp files left, lock file private", not [f for f in os.listdir(area("three")) if f.startswith(".board.") and f.endswith(".tmp")] and oct(os.stat(f"{area('three')}/board.lock").st_mode & 0o777) == "0o600")

# finding 3: a hanging server with no stored id costs at most one timeout per window; two failures stop the run's tries
ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(8)
hang = f"http://127.0.0.1:{ls.getsockname()[1]}/h/{SECRET}"
item("five", "h1", stage="building")
t0 = time.time(); r1 = board.refresh(area("five"), url=hang); d1 = time.time() - t0
item("five", "h1", stage="checking-work")
t0 = time.time(); r2 = board.refresh(area("five"), url=hang); d2 = time.time() - t0
ok("hanging server, no id: first call times out (failed), the next inside the window is skipped at once", r1 == "failed" and r2 == "limited" and d1 < notify.TIMEOUT + 3 and d2 < 1)
stub = f"{home}/stub_board.py"; open(stub, "w").write("n = []\ndef refresh(d, final=False):\n    n.append(1)\n    return 'failed'\n")
real = importlib.util.spec_from_file_location
importlib.util.spec_from_file_location = lambda name, path, *a, **k: real(name, stub if name == "_board" else path, *a, **k)
notify._board_fails = 0
try:
    for _ in range(5): notify.refresh_board(area("five"))
finally:
    importlib.util.spec_from_file_location = real
ok("refresh_board gives up for the rest of the run after 2 consecutive failures", notify._board_fails == 2)
sys.exit(0 if all(c for _, c in res) else 1)
PY
[ $? = 0 ] || fail=1
exit $fail
