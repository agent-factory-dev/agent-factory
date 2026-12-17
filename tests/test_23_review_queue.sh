#!/usr/bin/env bash
# Item 23: the dashboard's "Waiting on you" list and scores (lib/review_queue.py). Fixed fixture, fixed clock;
# temp AGENT_FACTORY_HOME only; no Claude, no network.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
TMPD="$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" || exit 1
export AGENT_FACTORY_HOME="$(cd "$TMPD" && pwd -P)"
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
export LC_ALL=de_DE.UTF-8
python3 -I - "$ROOT" "$AGENT_FACTORY_HOME" <<'PY'
import importlib.util, json, os, socket, subprocess, sys, time, urllib.request
from datetime import UTC, datetime
from pathlib import Path

root, home = Path(sys.argv[1]), Path(sys.argv[2])
fail = []
def ok(name, good, detail=""):
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"  [{detail}]"))
    if not good: fail.append(name)

spec = importlib.util.spec_from_file_location("rq", root / "lib" / "review_queue.py")
rq = importlib.util.module_from_spec(spec); spec.loader.exec_module(rq)

S = home / "sites" / "s1"
def ts(t): return datetime.fromisoformat(t).timestamp()
def item(i, journal=None, records=(), mtime=None, raw=None, title="# T"):
    h = S / "items" / i; (h / "runs").mkdir(parents=True)
    (h / "item.md").write_text(title + "\n")
    if mtime: os.utime(h / "item.md", (ts(mtime), ts(mtime)))
    if raw is not None: (h / "journal.json").write_text(raw)
    elif journal is not None: (h / "journal.json").write_text(json.dumps({"item": i, **journal}))
    for n, rec in enumerate(records):
        (h / "runs" / f"{i}-2026121{n}T000000000000Z.json").write_text(json.dumps(rec))
held = lambda why, **k: {"state": "held", "held_reason": why, **k}
item("a", held("needs-approval"))
item("b", held("unclear"))
item("c", held("stuck"), [{"outcome": "held: time limit: building ran over 30 minute(s)", "outcome_kind": "held"}])
item("d", held("stuck"))
item("e", raw="{not json")
item("f", held("<script>"))
item("g", {"state": "done", "ended": "2026-12-16T10:00:00Z", "taken": "2026-12-16T09:00:00Z", "attempt": 1},
     [{"outcome_kind": "done", "tokens": 1000}], "2026-12-16T08:30:00")
item("h", {"state": "done", "ended": "2026-12-16T11:00:00Z", "taken": "2026-12-15T10:00:00Z", "attempt": 3},
     [{"outcome_kind": "done", "tokens": 3000}], "2026-12-15T09:40:00")
item("i", {"state": "done", "ended": "2026-12-15T12:00:00Z", "taken": "2026-12-14T09:00:00Z", "attempt": 1},
     [{"outcome_kind": "held", "tokens": 500, "started": "2026-12-14T09:00:00Z", "ended": "2026-12-15T10:00:00Z"},
      {"outcome_kind": "done", "resumed": True, "tokens": 500, "started": "2026-12-15T10:30:00Z", "ended": "2026-12-15T12:00:00Z"}],
     "2026-12-14T09:00:00")
item("j", {"state": "done", "ended": "2026-12-01T10:00:00Z", "taken": "2026-12-01T09:00:00Z", "attempt": 1},
     [{"outcome_kind": "done", "tokens": 99999}], "2026-12-01T08:00:00")
item("k", {"state": "running", "stage": "building"})
(home / "sites" / "_template").mkdir()
now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

r = rq.read_all(now)
rows = {w["item"]: w for w in r["waiting"]}
ids = [w["item"] for w in r["waiting"]]
ok("each held item listed once; done, running and old items are not", sorted(ids) == ["a", "b", "c", "d", "e", "f"], ids)
ok("needs-approval: reason and the approve command", rows["a"]["reason"] == "needs-approval" and rows["a"]["command"] == "site-approve s1 a", rows["a"])
ok("unclear: dashboard command", rows["b"]["reason"] == "unclear" and rows["b"]["command"] == "factory-dashboard", rows["b"])
ok("time limit shown as time-limit", rows["c"]["reason"] == "time-limit", rows["c"])
ok("stuck stays stuck", rows["d"]["reason"] == "stuck")
ok("unreadable journal is listed, not hidden", rows["e"]["reason"] == rq.UNREADABLE and "s1/e" in r["unreadable"], rows["e"])
ok("a reason that is not a plain word shows as ?", rows["f"]["reason"] == "?", rows["f"])
ok("the same command text as the notifier", rows["a"]["command"] == rq.notify.Event("s1", "a", "needs-approval").next_command())

sc = r["scores"]["s1"]
want = {"done": 3, "done_without_help_pct": 33, "send_backs_per_done": 0.67, "inbox_wait_min": 16.7, "held_wait_min": 30.0, "tokens_per_done": 1667}
ok("scores match the hand-computed numbers", sc == want, sc)
ok("no sites, no crash", (lambda: (os.environ.__setitem__("AGENT_FACTORY_HOME", str(home / "none")), rq.read_all(now))[1])() == {"waiting": [], "scores": {}, "unreadable": []})
os.environ["AGENT_FACTORY_HOME"] = str(home)

# agent text: a title, a record outcome and an item id holding <script>
item("x<script>", held("stuck"), [{"outcome": "held: <script>alert(1)</script>", "outcome_kind": "held"}],
     title="# <script>alert(1)</script>")
with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = str(s.getsockname()[1])
srv = subprocess.Popen(["python3", "-I", str(root / "bin" / "factory-dashboard"), "--port", port],
                       env=dict(os.environ, AGENT_FACTORY_HOME=str(home)), stdout=subprocess.PIPE, text=True)
try:
    body = page = ""
    for _ in range(50):
        try:
            body = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=5).read().decode()
            page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
            break
        except OSError: time.sleep(0.1)
    d = json.loads(body) if body else {}
    ok("API carries waiting and scores", any(w["item"] == "x<script>" for w in d.get("waiting", [])) and "s1" in d.get("scores", {}))
    ok("no raw <script in the API text (agent text and ids are data)", "<script" not in body.lower() and "alert(1)" not in body)
    ok("no title or outcome text in the API", "alert" not in body)
    ok("the page escapes every inserted value", "esc(w.item)" in page and "esc(w.command)" in page and "esc(k)" in page and "innerHTML=wr" in page)
    ok("Waiting on you comes before the lanes", 0 < page.find("Waiting on you") < page.find('id="flow"'))
finally:
    srv.terminate(); srv.wait(timeout=5)
sys.exit(1 if fail else 0)
PY
