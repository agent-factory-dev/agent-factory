#!/usr/bin/env -S python3 -I
"""TEST ONLY: stands in for `claude` in tests/v1/test_build.py. It writes what it was given to $AGENT_FACTORY_HOME/saw-<n>.json, then
does what the `stub:` line of its ticket.md says, and answers in the shape of `claude -p --output-format json`. While
$AGENT_FACTORY_HOME/down exists it fails with that text, as a dead Claude does."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ["AGENT_FACTORY_HOME"])
ARGS = sys.argv[1:]


def after(flag):
    return ARGS[ARGS.index(flag) + 1] if flag in ARGS else ""


def git(*args):
    who = ["-c", "user.name=Stub", "-c", "user.email=stub@localhost"]
    r = subprocess.run(["git", *who, *args], check=False, capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
    return r.stdout.strip()


def commit(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")
    git("add", "-f", path)
    git("commit", "-q", "-m", f"stub: {path}")


def end(text, **over):
    done = {"type": "result", "subtype": "success", "is_error": False, "result": text, "usage": {"input_tokens": 70, "output_tokens": 30}}
    print(json.dumps(done | over))
    sys.exit(0)


files = Path(after("--add-dir"))
ticket = (files / "ticket.md").read_text(encoding="utf-8") if (files / "ticket.md").exists() else ""
mode = next((line.removeprefix("stub: ") for line in ticket.splitlines() if line.startswith("stub: ")), "")
n = len(list(HOME.glob("saw-*.json")))
saw = {"env": dict(os.environ), "args": ARGS, "cwd": os.getcwd(), "log": git("log", "--format=%s"), "remotes": git("remote", "-v")}
saw |= {"venv": Path(".venv", "installed").exists(), "pid": os.getpid()}
saw["files"] = {p.name: p.read_text(encoding="utf-8") for p in files.iterdir()}
(HOME / f"saw-{n}.json").write_text(json.dumps(saw), encoding="utf-8")

if (HOME / "down").exists():
    end((HOME / "down").read_text(encoding="utf-8"), is_error=True)
if not ticket:
    end('{"impact": 1, "confidence": "low", "size": "S", "why": "connection test"}')
answer = {"verdict": "done", "summary": f"Built it in {os.getcwd()}/src and tested it."}
if mode == "meddle":  # a checker that tries to change what it checks
    Path("README.md").write_text("changed by the checker\n", encoding="utf-8")
    commit("planted.txt", "from the checker\n")
if mode == "moved":  # somebody else pushes while the checker works
    bare = next((HOME / "github").glob("*/*.git"))
    subprocess.run(["git", "-C", str(bare), "update-ref", "refs/heads/factory/1", "refs/heads/trunk"], check=True)
if mode in ("check", "meddle", "moved"):
    line = {"line": "The output names the line", "met": True, "why": "seen"}
    end(json.dumps({"verdict": "PASS", "summary": "Met.", "lines": [line]}))
if mode == "hang":
    left = subprocess.Popen(["sleep", "300"], start_new_session=True)  # outlives its parent's process group
    (HOME / f"left-{n}").write_text(str(left.pid), encoding="utf-8")
    time.sleep(300)
if mode == "leak":
    end(json.dumps({"verdict": "done", "summary": "The token is ghp_" + "a" * 36}))
if mode == "nothing":
    end(json.dumps(answer))
if mode == "rewrite":
    git("reset", "-q", "--hard", "HEAD~1")
commit(f"work-{n}.txt", "built\n")
if mode == "denied":
    commit(".gitattributes", "* -diff\n")
if mode == "secret":
    commit("key.txt", "ghp_" + "a" * 36 + "\n")
if mode == "limit":
    end("You've hit your limit", is_error=True, api_error="usage_limit_reached", resets_at=time.time() + 3600)
if mode == "bad-once" and n == 0:
    end("I am done!")
if mode == "invalid":
    answer = {"verdict": "idea-invalid", "summary": "It already names the line."}
if mode == "blocked":
    answer = {"verdict": "blocked", "summary": "Which format?", "block_reason": "needs-decision"}
if mode == "ideas":
    answer["follow_ups"] = [{"title": "Colour the output", "what": "Red for broken links.", "why": "Easier to read."}]
end("Here it is:\n```json\n" + json.dumps(answer) + "\n```")
