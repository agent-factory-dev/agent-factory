#!/usr/bin/env bash
# Item 23: the dashboard's "Waiting on you" list and scores (lib/review_queue.py). Fixed fixture, fixed clock;
# temp AGENT_FACTORY_HOME only; no Claude, no network.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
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
U = "/Us" + "ers"
def ok(name, good, detail=""):
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"  [{detail}]"))
    if not good: fail.append(name)

spec = importlib.util.spec_from_file_location("rq", root / "lib" / "review_queue.py")
rq = importlib.util.module_from_spec(spec); spec.loader.exec_module(rq)

AREA = home / "areas" / "s1"; S = AREA / ".factory"; S.mkdir(parents=True); (S / "id").write_text("s1\n")
os.chdir(AREA)  # the queue reads the area holding the current folder
def ts(t): return datetime.fromisoformat(t).timestamp()
def item(i, journal=None, records=(), mtime=None, raw=None, title="# T"):
    h = S / "items" / i; (h / "runs").mkdir(parents=True)
    (h / "item.md").write_text(title + "\n")
    if mtime: os.utime(h / "item.md", (ts(mtime), ts(mtime)))
    if raw is not None: (h / "journal.json").write_text(raw)
    elif journal is not None: (h / "journal.json").write_text(json.dumps({"item": i, **journal}))
    for n, rec in enumerate(records):
        (h / "runs" / f"{i}-2026121{n}T000000000000Z.json").write_text(json.dumps(rec))
        (h / "runs" / f"{i}-2026121{n}T000000000000Z.md").write_text("# record <script>\n")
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
item("m", held("unclear"))
(S / "items" / "m" / "runs" / "m-20261215T000000000000Z.json").write_text("{bad")
(home / "areas" / "plain").mkdir()  # a folder that is not an area: never listed
now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

r = rq.read_all(now)
rows = {w["item"]: w for w in r["waiting"]}
ids = [w["item"] for w in r["waiting"]]
ok("each held item listed once; done, running and old items are not", sorted(set(ids)) == ["a", "b", "c", "d", "e", "f", "m"] and ids.count("m") == 2 and len(ids) == 8, ids)
ok("needs-approval: reason and the approve command", rows["a"]["reason"] == "needs-approval" and rows["a"]["command"] == "in the area folder: site-approve a", rows["a"])
cmds = {w["item"]: w["command"] for w in r["waiting"] if w["reason"] != rq.UNREADABLE or w["item"] != "m"}
ok("unclear: dashboard command", rows["b"]["reason"] == "unclear" and rows["b"]["command"] == "in the area folder: edit .factory/items/b/item.md, then site-run b", rows["b"])
ok("time limit: read the record, then run again", rows["c"]["reason"] == "time-limit"
   and rows["c"]["command"] == "in the area folder: read .factory/items/c/runs/c-20261210T000000000000Z.md, then site-run c", rows["c"])
ok("stuck: read the newest record, then run again or drop", rows["d"]["reason"] == "stuck"
   and rows["d"]["command"] == "in the area folder: read .factory/items/d/runs/, then site-run d or site-drop d", rows["d"])
ok("unreadable journal is listed, not hidden", rows["e"]["reason"] == rq.UNREADABLE and "s1/e" in r["unreadable"]
   and rows["e"]["command"] == "in the area folder: read .factory/items/e/journal.json", rows["e"])
bad_m = [w for w in r["waiting"] if w["item"] == "m" and w["reason"] == rq.UNREADABLE]
ok("unreadable sidecar: read that file", len(bad_m) == 1 and bad_m[0]["command"] == "in the area folder: read .factory/items/m/runs/m-20261215T000000000000Z.json", bad_m)
allcmds = [w["command"] for w in r["waiting"]]
ok("no command holds an absolute path or the home folder", not any(U in c or c.startswith("/") or " /" in c or str(home) in c for c in allcmds), allcmds)
evil = [rq.notify.Event("s1", "a", st, rs, f).text() for st in ("held", "time-limit", "unreadable") for rs in ("stuck", "unclear") for f in (U + "/x/y.md", "../../etc/passwd", "runs/../x.md", str(home) + "/journal.json")]
ok("no message holds an absolute path", not any(U in t or " /" in t or str(home) in t or ".." in t.replace("...", "") for t in evil), evil[:2])
ok("a reason that is not a plain word shows as ?", rows["f"]["reason"] == "?", rows["f"])
ok("the same command text as the notifier", rows["a"]["command"] == rq.notify.Event("s1", "a", "needs-approval").next_command())
ok("the dashboard row is the notifier's own text", rows["b"]["command"] == rq.notify.Event("s1", "b", "held", "unclear").next_command())

sc = r["scores"]["s1"]
want = {"done": 3, "done_without_help_pct": 33, "send_backs_per_done": 0.67, "inbox_wait_min": 16.7, "held_wait_min": 30.0, "tokens_per_done": 1667}
ok("scores match the hand-computed numbers", sc == want, sc)
os.chdir(home / "areas" / "plain")
ok("outside any area, no crash: nothing listed", rq.read_all(now) == {"waiting": [], "scores": {}, "unreadable": [], "notify_problems": [], "words": {}, "stages": {}})
os.chdir(AREA)

# agent text: a title, a record outcome and an item id holding <script>
item("x<script>", held("stuck"), [{"outcome": "held: <script>alert(1)</script>", "outcome_kind": "held"}],
     title="# <script>alert(1)</script>")
with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = str(s.getsockname()[1])
srv = subprocess.Popen(["python3", "-I", str(root / "bin" / "factory-dashboard"), "--port", port],
                       env=dict(os.environ, AGENT_FACTORY_HOME=str(home)), cwd=AREA, stdout=subprocess.PIPE, text=True)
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
    ok("the page escapes every inserted value", "esc(w.item)" in page and "esc(w.command)" in page and "esc(k)" in page and "esc(l.stage)" in page and "+l.stage+" not in page and "innerHTML=wr" in page)
    ok("Waiting on you comes before the lanes", 0 < page.find("Waiting on you") < page.find('id="flow"'))
finally:
    srv.terminate(); srv.wait(timeout=5)
sys.exit(1 if fail else 0)
PY
