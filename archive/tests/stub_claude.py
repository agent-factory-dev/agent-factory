#!/usr/bin/env -S python3 -I
"""TEST ONLY: the stand-in for `claude` that the tests put in front of the factory (no Claude call, no network).

tests/make-stub-claude.sh compiles a tiny binary that execs this script (the wall's "binary pinned" row wants a real
executable); a test sets FACTORY_CLAUDE to that binary. Installed code knows nothing of it: site-run, item-check and
the proposals draft start it exactly as they start the real claude (session_plan, the session env allowlist,
claude_result.parse), so the tests cover the real session path. It answers by the session's shape:

  --agent agent-factory:builder   commits stub-<id>.txt ("attempt N[ after: <reasons>]") in its working folder (the
                                  work clone), as a builder would; answers "(stub) built <id>, attempt N" (100 tokens)
  --agent agent-factory:checker   PASS or SEND BACK (50 tokens); a prompt that starts "You are the area's own stage"
                                  is an area stage (item 24b): PASS
  --tools "" and "=== ITEM ==="   the item check: clear if the item's "Done when" has a list line of 4+ words; the kind
                                  is the recipe's only kind, else the first whose name words all appear in the item
  anything else                   "(stub claude) ok"

Per-test modes are files in $AGENT_FACTORY_HOME (the session env passes that one variable and nothing else):
  stub-checker   pass | fail | fail-once (SEND BACK on attempt 1 only). No file: the item's `stub-checker:` line, else pass.
More (a hostile builder, deny-path changes, a kill at a step) is added by a test-only launcher that wraps site-run's
real_builder / real_checker from outside (tests/run_kill.py, tests/deny_build.py), or by a test's own script.
Lines in the item: `stub-builder: dirty` (the branch changes README and the trusted main's README changes too: the
merge conflicts), `stub-reply: <text>` (the builder's answer; "\\n" = newline), `stub-checker: <mode>`, `stub-text: <text>`
(a line the builder adds to its stub-<id>.txt, as given), `stub-file: <path>` (the builder writes that path too),
`stub-text-removed: <text>` (one commit adds gone.txt with the text, the next removes it: the net diff is clean).
The attempt is the item journal's (<area>/.factory/items/<id>/journal.json; CLAUDE_CONFIG_DIR is <area>/.factory/config).
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

H = Path(os.environ.get("AGENT_FACTORY_HOME") or "/nonexistent")
SITE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "/nonexistent").parent
GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
    "GIT_AUTHOR_NAME": "Stub Builder", "GIT_AUTHOR_EMAIL": "stub@localhost",
    "GIT_COMMITTER_NAME": "Stub Builder", "GIT_COMMITTER_EMAIL": "stub@localhost",
}  # fmt: skip


def answer(text, tokens):
    usage = {"input_tokens": tokens, "output_tokens": 0}
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text, "usage": usage}))
    sys.exit(0)


def git(cwd, *args, data=None):
    r = subprocess.run(["git", "-C", str(cwd), *args], env=GIT_ENV, input=data, capture_output=True, check=True)
    return r.stdout.decode().strip()


def mode_file(name):
    p = H / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def item_of(prompt):
    """(item id, item text) from a builder's or checker's prompt (lib/kinds.py)."""
    m = re.search(r"^=== ITEM \(([^)\n]*)\) ===\n(.*?)\n(?:\n?=== )", prompt, re.MULTILINE | re.DOTALL)
    return (m.group(1), m.group(2)) if m else ("", "")


def attempt(item_id):
    try:
        return int(json.loads((SITE / "items" / item_id / "journal.json").read_text(encoding="utf-8")).get("attempt") or 1)
    except (OSError, ValueError, TypeError):
        return 1


def builder(prompt):
    item_id, item_text = item_of(prompt)
    n, work = attempt(item_id), Path.cwd()
    sent = prompt.split("=== SENT BACK BY THE CHECKER: fix exactly these reasons, commit, report ===\n", 1)
    reasons = sent[1].removesuffix("\n") if len(sent) == 2 else ""
    f = work / f"stub-{item_id}.txt"
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"attempt {n}" + (f" after: {reasons}" if reasons else "") + "\n")
        if t := re.search(r"^stub-text:[ \t]*(.*)$", item_text, re.MULTILINE):  # a line the builder writes as given
            fh.write(t.group(1) + "\n")
    git(work, "add", f.name)
    if p := re.search(r"^stub-file:[ \t]*(\S+)[ \t]*$", item_text, re.MULTILINE):  # also writes this path (e.g. .github/...)
        (work / p.group(1)).parent.mkdir(parents=True, exist_ok=True)
        (work / p.group(1)).write_text(f"attempt {n}\n", encoding="utf-8")
        git(work, "add", p.group(1))
    git(work, "commit", "-q", "-m", f"stub build of {item_id}, attempt {n}")
    if t := re.search(r"^stub-text-removed:[ \t]*(.*)$", item_text, re.MULTILINE):  # added in one commit, removed in the next
        (work / "gone.txt").write_text(t.group(1) + "\n", encoding="utf-8")
        git(work, "add", "gone.txt")
        git(work, "commit", "-q", "-m", "stub: add gone.txt")
        git(work, "rm", "-q", "gone.txt")
        git(work, "commit", "-q", "-m", "stub: remove gone.txt")
    if re.search(r"^stub-builder:\s*dirty\s*$", item_text, re.MULTILINE):  # a change that clashes at finish
        (work / "README.md").write_text("changed on the branch\n")
        git(work, "commit", "-q", "-am", "stub: change README on the branch")
        repo = SITE / "repo"  # ... while the trusted main's README changes too: the merge will conflict
        blob = git(repo, "hash-object", "-w", "--stdin", data=b"main changed it too\n")
        tree = git(repo, "mktree", data=f"100644 blob {blob}\tREADME.md\n".encode())
        git(repo, "update-ref", "refs/heads/main", git(repo, "commit-tree", tree, "-p", "main", "-m", "stub: main moved"))
    m = re.search(r"^stub-reply:[ \t]*(.*)$", item_text, re.MULTILINE)  # a hostile reply ("\\n" = newline)
    answer(m.group(1).replace("\\n", "\n") if m else f"(stub) built {item_id}, attempt {n}", 100)


def checker(prompt):
    item_id, item_text = item_of(prompt)
    n = attempt(item_id)
    stage = re.match(r"You are the area's own stage '([^'\n]*)'", prompt)
    if stage:  # an area stage (item 24b): its own checks, judged like the checker
        answer(f"PASS\n\n(stub) stage {stage.group(1)}: every check is met.", 50)
    mode = mode_file("stub-checker").strip()
    if not mode:
        m = re.search(r"^stub-checker:\s*(fail-once|pass|fail)\s*$", item_text, re.MULTILINE)
        mode = m.group(1) if m else "pass"
    if mode not in ("pass", "fail", "fail-once"):
        sys.exit(f"stub claude: unknown stub-checker mode {mode!r}")
    if mode == "fail" or (mode == "fail-once" and n == 1):
        answer("SEND BACK\n\n(stub) Done-when line 1 is not met: no proof found in the diff.", 50)
    answer("PASS\n\n(stub) every Done-when line is met.", 50)


def item_check(prompt):
    item_text = prompt.split("=== ITEM ===\n", 1)[1]
    m = re.search(r"^#{1,3}\s*Done when\s*$(.*?)(?=^#{1,3}\s|\Z)", item_text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    bullet = re.compile(r"^\s*[-*]\s+(\[.\]\s*)?")
    lines = [bullet.sub("", ln) for ln in (m.group(1) if m else "").splitlines() if bullet.match(ln)]
    menu = re.search(r"^=== KINDS OF WORK [^\n]*===\n(.*?)\n=== ", prompt, re.MULTILINE | re.DOTALL)
    known = [ln[2:].split(":", 1)[0] for ln in (menu.group(1) if menu else "").splitlines() if ln.startswith("- ")]
    low = item_text.lower()
    picked = known[0] if len(known) == 1 else next((k for k in known if all(w in low for w in k.lower().split())), "")
    if any(len(ln.split()) >= 4 for ln in lines):
        text, questions = "(stub) Done-when lines found; treated as clear.", []
    else:
        text = "(stub) no checkable Done-when lines."
        questions = ['The item has no "Done when" section with checkable lines: how would we know it is done?']
    answer(text + "\n" + json.dumps({"questions": questions, "kind": picked}), 0)


def main(argv):
    prompt = argv[argv.index("-p") + 1] if "-p" in argv[:-1] else ""
    agent = argv[argv.index("--agent") + 1] if "--agent" in argv[:-1] else ""
    if agent == "agent-factory:builder":
        builder(prompt)
    if agent == "agent-factory:checker":
        checker(prompt)
    if "=== ITEM ===\n" in prompt and "--tools" in argv:
        item_check(prompt)
    answer("(stub claude) ok", 2)


if __name__ == "__main__":
    main(sys.argv[1:])
