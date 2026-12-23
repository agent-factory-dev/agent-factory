"""Stands in for the `claude` program in the live recovery tests (tests/factory/recovery_live.py), which writes a copy of it and a plan.json
into one folder and names the copy in FACTORY_CLAUDE. The plan says, per role, what a session of that role does; it is read when the
session starts. A role that the plan does not name, or names `real`, gets the real Claude Code, with the PATH a session normally has.

  unreachable   the real Claude Code, with a closed local port for the address of its API: a true connection failure
  hang          works for ever: a session to kill
  blocked       ends at once with a valid builder result: blocked, needs-decision
"""

import json
import os
import sys
import time
from pathlib import Path

CLOSED = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9", "CLAUDE_CODE_MAX_RETRIES": "1"}
BLOCKED = {"verdict": "blocked", "summary": "A test: there is nothing to build.", "block_reason": "needs-decision", "follow_ups": []}


def main():
    plan = json.loads(Path(__file__).with_name("plan.json").read_text(encoding="utf-8"))
    args = sys.argv[1:]
    agent = args[args.index("--agent") + 1] if "--agent" in args else ""
    does = plan["roles"].get(agent.rpartition(":")[2], "real")
    env = {**os.environ, "PATH": plan["path"]}
    if does in ("real", "unreachable"):
        os.execve(plan["claude"], [plan["claude"], *args], env | (CLOSED if does == "unreachable" else {}))
    if does == "hang":
        time.sleep(4 * 60 * 60)
    elif does == "blocked":
        result = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": json.dumps(BLOCKED),
            "total_cost_usd": 0,
            "usage": {},
        }
        print(json.dumps(result))
    else:
        sys.exit(f"the plan has no {does!r}")


if __name__ == "__main__":
    main()
