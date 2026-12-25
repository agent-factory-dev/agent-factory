#!/usr/bin/env python3
"""Done-when checks for item 01. Uses a temp AGENT_FACTORY_HOME and a free port; never touches .factory-home."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "events"


def _free_port():  # a free port per run, so two copies of this test (or another service) never collide
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return str(s.getsockname()[1])


PORT = _free_port()
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=5) as r:
        return r.read().decode()


def snapshot(d):
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(Path(d).rglob("*")) if p.is_file()}


def run_event(home, *args):
    env = dict(os.environ, AGENT_FACTORY_HOME=str(home))
    return subprocess.run(
        [str(ROOT / "bin" / "factory-event"), *args],
        check=False,
        env=env,
        capture_output=True,
        text=True,
    )


tmp = Path(tempfile.mkdtemp(prefix="factory-test-"))
server = None
try:
    # Check 1: factory-event
    ev_home = tmp / "ev"
    r = run_event(ev_home, "pseudo", "01", "building", "test")
    f = ev_home / "events" / "pseudo.jsonl"
    lines = f.read_text().splitlines() if f.exists() else []
    ok = r.returncode == 0 and len(lines) == 1
    if ok:
        e = json.loads(lines[0])
        ok = e["site"] == "pseudo" and e["item"] == "01" and e["stage"] == "building" and e["doing"] == "test" and "T" in e["time"]
    check("factory-event adds one valid line", ok, r.stderr)
    r = run_event(ev_home, "pseudo", "01", "flying", "x")
    check(
        "bad stage refused with a message, nothing added",
        r.returncode != 0 and "stage" in r.stderr and len(f.read_text().splitlines()) == 1,
        r.stderr,
    )
    r = run_event(ev_home, "pseudo", "01", "done", "ok", "minutes=3", "tokens=100", "reason=fine")
    check(
        "optional minutes/tokens/reason accepted",
        r.returncode == 0 and len(f.read_text().splitlines()) == 2,
    )

    # Check 2: dashboard shows fixture
    home = tmp / "home"
    shutil.copytree(FIX, home / "events")
    before = snapshot(home)
    env = dict(os.environ, AGENT_FACTORY_HOME=str(home), FACTORY_PORT=PORT)
    server = subprocess.Popen(
        [str(ROOT / "bin" / "factory-dashboard")],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    for _ in range(50):
        try:
            page = get("/")
            break
        except OSError:
            time.sleep(0.1)
    else:
        page = ""
    check("dashboard serves the page", "<html" in page and "Agent Factory" in page)
    check(
        "page refreshes itself every 5 s without reload",
        "setInterval(tick,5000)" in page and "/api/state" in page,
    )
    state = json.loads(get("/api/state"))
    check(
        "default site is the one with the newest open event, picker lists both sites",
        state["site"] == "pseudo" and state["sites"] == ["other", "pseudo"],
    )
    stage_of = {i["item"]: i["stage"] for i in state["items"]}
    want = {
        "01": "done",
        "02": "building",
        "03": "held",
        "04": "queued",
        "05": "checking-item",
        "06": "checking-work",
    }
    check("items sit in the right stages", stage_of == want, str(stage_of))
    check(
        "lanes in order left to right",
        [l["stage"] for l in state["lanes"]] == ["queued", "checking-item", "building", "checking-work", "done"]
        and [l["stage"] for l in state["side"]] == ["sent-back", "held", "dropped"],
    )
    check(
        "counts per stage",
        state["counts"]["done"] == 1 and state["counts"]["building"] == 1 and state["counts"]["held"] == 1,
    )
    item1 = next(i for i in state["items"] if i["item"] == "01")
    check(
        "numbers: minutes, tokens, send-backs",
        item1["minutes"] == 35 and item1["tokens"] == 99000 and item1["send_backs"] == 1 and item1["outcome"] == "done",
        str(item1),
    )
    check(
        "doing-now present for a stage",
        state["doing_now"]["building"]["doing"] == "tidying the log",
    )
    check(
        "feed: newest first, at most 30",
        0 < len(state["feed"]) <= 30 and state["feed"][0]["time"] >= state["feed"][-1]["time"],
    )
    other = json.loads(get("/api/state?site=other"))
    check(
        "site picker switches site",
        other["site"] == "other" and [i["item"] for i in other["items"]] == ["A1"],
    )

    # Check 4: read-only
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/state", data=b"x", method="POST")
    try:
        urllib.request.urlopen(req, timeout=5)
        post_ok = False
    except urllib.error.HTTPError as ex:
        post_ok = ex.code >= 400
    check("POST is not accepted", post_ok)
    check("dashboard wrote nothing", snapshot(home) == before)
    src = (ROOT / "bin" / "factory-dashboard").read_text()
    banned = [
        "open(",
        "write_text",
        "write_bytes",
        "urlopen",
        "requests",
        "socket.",
        "subprocess",
        "os.remove",
        "mkdir",
    ]
    check(
        "source has no write or network calls",
        not [b for b in banned if b in src],
        str([b for b in banned if b in src]),
    )
    dash = str(ROOT / "bin" / "factory-dashboard")
    r = subprocess.run(["python3", "-I", dash, "--help"], capture_output=True, text=True, check=False)
    check(
        "--help prints usage, no traceback",
        r.returncode == 0 and "--port" in r.stdout and not r.stderr,
    )
    r = subprocess.run(
        ["python3", "-I", dash, "--port", "x"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    check("bad port is a clean error", r.returncode == 2 and "Traceback" not in r.stderr)
    r = subprocess.run(
        ["python3", "-I", dash, "--port", PORT],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    check(
        "busy port is a clean error",
        r.returncode == 1 and "Traceback" not in r.stderr and "--port" in r.stderr,
    )
    check("listens on 127.0.0.1 only", '("127.0.0.1", port)' in src)

    # D05: one board for every area, from events alone, started from a folder that is not an area
    h2 = tmp / "home2"
    (h2 / "events").mkdir(parents=True)
    ev = lambda t, site, item, stage, **kw: json.dumps(
        {"time": t, "site": site, "item": item, "stage": stage, "title": f"T {item}", "doing": "x", **kw}
    )
    (h2 / "events" / "alpha.jsonl").write_text(
        "\n".join(
            [
                ev("2026-12-19T10:00:00Z", "alpha", "a1", "done"),
                ev("2026-12-19T10:05:00Z", "alpha", "a2", "held", reason="needs-approval"),
                ev("2026-12-19T10:06:00Z", "alpha", "a3", "queued"),
            ]
        )
        + "\n"
    )
    (h2 / "events" / "beta.jsonl").write_text(
        "\n".join(
            [
                ev("2026-12-19T09:00:00Z", "beta", "b1", "held", reason="stuck", doing="which branch?"),
                ev("2026-12-19T09:30:00Z", "beta", "b2", "building"),
                ev("2026-12-19T11:00:00Z", "beta", "b3", "done"),
            ]
        )
        + "\n"
    )
    (h2 / "events" / "gamma.jsonl").write_text(
        ev("2026-12-19T08:00:00Z", "gamma", "g1", "held", reason="needs-login")
        + "\n"
        + ev("2026-12-19T12:00:00Z", "gamma", "g2", "done")
        + "\n"
    )
    port2 = _free_port()
    env2 = dict(os.environ, AGENT_FACTORY_HOME=str(h2), FACTORY_PORT=port2)
    server2 = subprocess.Popen([str(ROOT / "bin" / "factory-dashboard")], env=env2, cwd="/", stdout=subprocess.PIPE, text=True)
    try:
        for _ in range(50):
            try:
                st2 = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port2}/api/state", timeout=5).read().decode())
                break
            except OSError:
                time.sleep(0.1)
        else:
            st2 = {}
        areas = {a["site"]: a for a in st2.get("areas", [])}
        check("all-areas strip lists every area", sorted(areas) == ["alpha", "beta", "gamma"], str(sorted(areas)))
        check(
            "strip: per-stage counts",
            areas.get("alpha", {}).get("counts", {}).get("done") == 1
            and areas.get("alpha", {}).get("counts", {}).get("held") == 1
            and areas.get("beta", {}).get("counts", {}).get("building") == 1
            and areas.get("gamma", {}).get("counts", {}).get("done") == 1,
        )
        oh = lambda n: (areas.get(n, {}).get("oldest_held") or {}).get("item")
        check(
            "strip: oldest held item per area",
            (oh("alpha"), oh("beta"), oh("gamma")) == ("a2", "b1", "g1"),
            str((oh("alpha"), oh("beta"), oh("gamma"))),
        )
        page2 = urllib.request.urlopen(f"http://127.0.0.1:{port2}/", timeout=5).read().decode()
        check("page has the all-areas table and a row per area", 'id="areas"' in page2 and "arearow" in page2)
        wait = {(w["site"], w["item"]): w for w in st2.get("waiting", [])}
        check(
            "waiting on you: a held event of every area, from cwd=/",
            sorted(wait) == [("alpha", "a2"), ("beta", "b1"), ("gamma", "g1")],
            str(sorted(wait)),
        )
        check(
            "waiting rows carry the reason and what the event says, no archived command",
            wait.get(("alpha", "a2"), {}).get("reason") == "needs-approval"
            and wait.get(("alpha", "a2"), {}).get("command", "").startswith("see")
            and "which branch?" in wait.get(("beta", "b1"), {}).get("command", ""),
            str(wait),
        )
        check(
            "default area: the newest non-done event (alpha a3 queued at 10:06 vs beta b2 at 09:30)",
            st2.get("site") == "alpha",
            str(st2.get("site")),
        )
    finally:
        server2.terminate()
        server2.wait(timeout=5)
    # v1: the board factory's metrics come from events/v1.jsonl (tests/factory/test_telemetry.py checks the numbers)
    check("no v1 events: no v1 section", st2.get("v1", "missing") is None, str(st2.get("v1", "missing")))
    h4 = tmp / "h4"
    (h4 / "events").mkdir(parents=True)
    hours_ago = lambda h: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - h * 3600))
    v1ev = lambda h, item, frm, to, what="move", why="", tokens=0: json.dumps(
        {"ts": hours_ago(h), "item": item, "who": "code", "what": what, "from": frm, "to": to, "why": why, "tokens": tokens, "cost": 0}
    )
    (h4 / "events" / "v1.jsonl").write_text(
        "\n".join(
            [
                v1ev(9, "factory-site.ticket.1", "Ready", "Taken"),
                v1ev(9, "factory-site.ticket.1", "", "", "job-type", "Fix"),
                v1ev(8, "factory-site.ticket.1", "Taken", "Building"),
                v1ev(6, "factory-site.ticket.1", "Building", "Checking", tokens=1200),
                v1ev(5, "factory-site.ticket.1", "Merging", "Done"),
                v1ev(4, "factory-site.ticket.2", "Taken", "Building"),
                v1ev(1, "factory-site.ticket.2", "", "", "stuck", "3 h 0 min in Building"),
                "not json",
            ]
        )
        + "\n"
    )
    port4 = _free_port()
    server4 = subprocess.Popen(
        [sys.executable, "-I", str(ROOT / "bin" / "factory-dashboard")],
        env=dict(os.environ, AGENT_FACTORY_HOME=str(h4), FACTORY_PORT=port4),
        cwd="/",
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        st4 = {}
        for _ in range(50):
            try:
                st4 = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port4}/api/state", timeout=5).read().decode())
                break
            except OSError:
                time.sleep(0.1)
        v1 = st4.get("v1") or {"results": {}, "working": []}
        fix = {k["job_type"]: k for k in v1["results"].get("job_types", [])}.get("Fix", {})
        check(
            "v1: done, merge rate, tokens per job type and time in state",
            len(v1["results"].get("done", [])) == 1
            and v1["results"]["merge_rate"] == 1
            and fix.get("tokens") == 1200
            and {"state": "Building", "times": 1, "median_seconds": 7200, "longest_seconds": 7200} in v1["results"]["states"],
            str(v1),
        )
        check(
            "v1: the item being worked, marked stuck",
            [(w["item"], w["state"], w["stuck"]) for w in v1["working"]] == [("factory-site.ticket.2", "Building", True)],
            str(v1["working"]),
        )
        page4 = urllib.request.urlopen(f"http://127.0.0.1:{port4}/", timeout=5).read().decode()
        check("page has the v1 section", 'id="v1"' in page4 and "Board factory: last 7 days" in page4)
        check("v1: reading writes nothing", sorted(p.name for p in h4.rglob("*")) == ["events", "v1.jsonl"])
    finally:
        server4.terminate()
        server4.wait(timeout=5)
    # Projects section: a fixture project (done, claimed, claimed with a lapsed lease, held) in a registry in a temp home
    h3 = tmp / "h3"
    pdir = tmp / "fixproj"
    (h3).mkdir()
    pdir.mkdir()
    (pdir / "project.md").write_text(
        "---\nproject: fix\nfence: [D01, D02, D03, D04]\n---\n\n# Fix\n\n## Goal (one sentence)\nShip the fixture.\n\n## Next\nx\n"
    )

    def deliverable(n, status, by="none", exp="none", needs="[]", held="none"):
        (pdir / f"D0{n}-x.md").write_text(
            f"---\nid: D0{n}\ntitle: Thing {n}\nstatus: {status}\nclaimed-by: {by}\nclaimed-at: none\nexpires: {exp}\n"
            f"held-reason: {held}\nneeds: {needs}\ntouches: [f{n}]\nbranch: b{n}\n---\n\n## Log\n"
        )

    deliverable(1, "done")
    deliverable(2, "claimed", "who-live", "2099-01-01T00:00Z")
    deliverable(3, "claimed", "who-gone", "2020-01-01T00:00Z")
    deliverable(4, "held", "who-held", "none", "[D01]", "Which colour for the bar?")
    (h3 / "projects.json").write_text(json.dumps({"projects": [str(pdir), str(tmp / "nowhere")]}))
    port3 = _free_port()
    server3 = subprocess.Popen(
        [str(ROOT / "bin" / "factory-dashboard")],
        env=dict(os.environ, AGENT_FACTORY_HOME=str(h3), FACTORY_PORT=port3),
        cwd="/",
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        st3 = {}
        for _ in range(50):
            try:
                st3 = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port3}/api/state", timeout=5).read().decode())
                break
            except OSError:
                time.sleep(0.1)
        pj = {p["project"]: p for p in st3.get("projects", [])}
        fx = pj.get("fix", {})
        rows = {d["id"]: d for d in fx.get("deliverables", [])}
        check(
            "projects: the four fixture rows with status",
            {k: v["status"] for k, v in rows.items()} == {"D01": "done", "D02": "claimed", "D03": "claimed", "D04": "held"},
            str(rows),
        )
        check(
            "projects: goal and done out of the fence",
            fx.get("goal") == "Ship the fixture." and (fx.get("done"), fx.get("total")) == (1, 4),
            str((fx.get("goal"), fx.get("done"))),
        )
        check(
            "projects: ready flags (only the lapsed claim is ready)",
            {k: v["ready"] for k, v in rows.items()} == {"D01": False, "D02": False, "D03": True, "D04": False},
            str({k: v["ready"] for k, v in rows.items()}),
        )
        check("projects: lapsed flag only on the lapsed lease", [k for k, v in rows.items() if v["lapsed"]] == ["D03"])
        check(
            "projects: an unreadable folder is one line, not a crash",
            any(p.get("unreadable") for p in st3.get("projects", [])) and "fix" in pj,
        )
        w3 = [w for w in st3.get("waiting", []) if w["item"] == "fix-D04"]
        check(
            "waiting on you: the held deliverable with its question",
            len(w3) == 1 and w3[0]["reason"] == "Which colour for the bar?",
            str(w3),
        )
        page3 = urllib.request.urlopen(f"http://127.0.0.1:{port3}/", timeout=5).read().decode()
        check("page has the Projects section and marks a lapsed lease", 'id="projects"' in page3 and "lapsed" in page3 and "drow" in page3)
    finally:
        server3.terminate()
        server3.wait(timeout=5)
finally:
    if server:
        server.terminate()
        server.wait(timeout=5)
    shutil.rmtree(tmp, ignore_errors=True)

print("FAILED: " + ", ".join(failures) if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
