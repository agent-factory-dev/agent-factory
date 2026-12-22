#!/usr/bin/env python3
"""TEST ONLY: the stand-in for `claude -p` that the session starter starts (tests/test_34_starter.py). No Claude call.

It reads the starter's brief (the project folder, the deliverable id and its own name), appends one line to
$AGENT_FACTORY_HOME/stub-runs.txt and its arguments (JSON) to stub-args.txt, and acts by the mode in $AGENT_FACTORY_HOME/stub-mode:
  take       claim it, then exit without done (the claim is left behind)
  busy       claim it, wait until $AGENT_FACTORY_HOME/release exists, then exit without done
  takelimit  claim it, then exit with the usage-limit result of `limit`
  done       claim it, tick its boxes, write Proof, run done
  limit      print a usage-limit result with a reset 2 hours ahead and exit (claims nothing)
  hang       wait until $AGENT_FACTORY_HOME/release exists, then behave like take
It also appends `<id> token-set=<True|False>` to $AGENT_FACTORY_HOME/stub-env.txt (whether CLAUDE_CODE_OAUTH_TOKEN reached it; never the value).
It prints the real `claude -p --output-format json` result shape."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ["AGENT_FACTORY_HOME"])
brief = next((a for a in sys.argv[1:] if "deliverable" in a), "")
folder = re.search(r"project in (.+?)\. Read", brief).group(1)
did = re.search(r"deliverable (D\d\d) ", brief).group(1)
who = re.search(r"Your name is (\S+): claim", brief).group(1)
mode = (HOME / "stub-mode").read_text().strip() if (HOME / "stub-mode").exists() else "take"
with open(HOME / "stub-runs.txt", "a") as f:
    f.write(f"{did} {who} {mode} {os.getcwd()}\n")
with open(HOME / "stub-args.txt", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
with open(HOME / "stub-env.txt", "a") as f:
    f.write(f"{did} token-set={'CLAUDE_CODE_OAUTH_TOKEN' in os.environ}\n")


def cmd(*a):
    return subprocess.run([sys.executable, "-I", str(ROOT / "bin" / "factory-project"), *a], check=False, capture_output=True, text=True)


def result(text, error=False, extra=None):
    d = {"type": "result", "subtype": "success", "is_error": error, "result": text, "usage": {"input_tokens": 1, "output_tokens": 1}}
    print(json.dumps({**d, **(extra or {})}))


def limit():
    result("You've hit your usage limit", True, {"api_error_status": 429, "resets_at": time.time() + 7200})
    sys.exit(0)


def wait_release():
    while not (HOME / "release").exists():
        time.sleep(0.2)


if mode == "limit":
    limit()
if mode == "hang":
    wait_release()
r = cmd("take", folder, did, who)
if r.returncode != 0:
    result("take refused: stopping")
    sys.exit(0)
if mode == "takelimit":
    limit()
if mode == "busy":
    wait_release()
if mode == "done":
    p = next(Path(folder).glob(f"{did}-*.md"))
    p.write_text(p.read_text().replace("- [ ]", "- [x]").replace("## Proof\n", "## Proof\nstub -> ok\n"))
    subprocess.run(["git", "-C", folder, "commit", "-q", "-am", "stub proof"], check=False, capture_output=True)
    cmd("done", folder, did, who)
result(f"stub {mode} {did}")
