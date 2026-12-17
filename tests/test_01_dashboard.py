#!/usr/bin/env python3
"""Done-when checks for item 01. Uses a temp AGENT_FACTORY_HOME and port 7499; never touches .factory-home."""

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
PORT = "7499"
failures = []


def check(name, ok, detail=""):
    print(
        ("PASS " if ok else "FAIL ")
        + name
        + (f"  [{detail}]" if detail and not ok else "")
    )
    if not ok:
        failures.append(name)


def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=5) as r:
        return r.read().decode()


def snapshot(d):
    return {
        str(p.relative_to(d)): p.read_bytes()
        for p in sorted(Path(d).rglob("*"))
        if p.is_file()
    }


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
        ok = (
            e["site"] == "pseudo"
            and e["item"] == "01"
            and e["stage"] == "building"
            and e["doing"] == "test"
            and "T" in e["time"]
        )
    check("factory-event adds one valid line", ok, r.stderr)
    r = run_event(ev_home, "pseudo", "01", "flying", "x")
    check(
        "bad stage refused with a message, nothing added",
        r.returncode != 0
        and "stage" in r.stderr
        and len(f.read_text().splitlines()) == 1,
        r.stderr,
    )
    r = run_event(
        ev_home, "pseudo", "01", "done", "ok", "minutes=3", "tokens=100", "reason=fine"
    )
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
        "default site is pseudo, picker lists both sites",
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
        [l["stage"] for l in state["lanes"]]
        == ["queued", "checking-item", "building", "checking-work", "done"]
        and [l["stage"] for l in state["side"]] == ["sent-back", "held"],
    )
    check(
        "counts per stage",
        state["counts"]["done"] == 1
        and state["counts"]["building"] == 1
        and state["counts"]["held"] == 1,
    )
    item1 = next(i for i in state["items"] if i["item"] == "01")
    check(
        "numbers: minutes, tokens, send-backs",
        item1["minutes"] == 35
        and item1["tokens"] == 99000
        and item1["send_backs"] == 1
        and item1["outcome"] == "done",
        str(item1),
    )
    check(
        "doing-now present for a stage",
        state["doing_now"]["building"]["doing"] == "tidying the log",
    )
    check(
        "feed: newest first, at most 30",
        0 < len(state["feed"]) <= 30
        and state["feed"][0]["time"] >= state["feed"][-1]["time"],
    )
    other = json.loads(get("/api/state?site=other"))
    check(
        "site picker switches site",
        other["site"] == "other" and [i["item"] for i in other["items"]] == ["A1"],
    )

    # Check 4: read-only
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/api/state", data=b"x", method="POST"
    )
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
    r = subprocess.run(
        ["python3", "-I", dash, "--help"], capture_output=True, text=True, check=False
    )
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
    check(
        "bad port is a clean error", r.returncode == 2 and "Traceback" not in r.stderr
    )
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
finally:
    if server:
        server.terminate()
        server.wait(timeout=5)
    shutil.rmtree(tmp, ignore_errors=True)

print("FAILED: " + ", ".join(failures) if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
