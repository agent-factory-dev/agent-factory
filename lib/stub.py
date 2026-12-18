"""The stub builder, checker and agent stage of site-run (FACTORY_STUB=1: no Claude calls). Loaded by path from bin/site-run.

The fake builder commits a file stub-<id>.txt in the work clone (git only inside the sandbox, through the caller's
sgit); the fake checker answers by FACTORY_STUB_CHECKER=pass|fail|fail-once, else a line "stub-checker: ..." in
the item, else pass; the fake agent stage (item 24b) says PASS. Each builds the same prompt a real session gets (and
ignores it), so a bad prompt fails here too.
`g` is bin/site-run itself (kinds, sgit, git, gout, gout_in).
"""

import os
import re


def builder(g, run, item_id, work, attempt, reasons, item_text="", recipe="", branch="", kind=""):
    """The fake builder: a file committed in the work clone (git runs inside the sandbox).
    It builds the same prompt a real builder gets (and ignores it), so a bad prompt fails here too."""
    g.kinds.build_prompt(item_id, item_text, recipe, work, branch, reasons, kind)
    f = work / f"stub-{item_id}.txt"
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"attempt {attempt}" + (f" after: {reasons}" if reasons else "") + "\n")
    g.sgit(run, work, "add", f.name, write=[work])
    g.sgit(run, work, "commit", "-q", "-m", f"stub build of {item_id}, attempt {attempt}", write=[work])
    if re.search(r"^stub-builder:\s*dirty\s*$", item_text, re.MULTILINE):  # a change that clashes at finish
        (work / "README.md").write_text("changed on the branch\n")
        g.sgit(run, work, "commit", "-q", "-am", "stub: change README on the branch", write=[work])
        repo = run.site_dir / "repo"  # ... while the trusted main's README changes too: the merge will conflict
        blob = g.gout_in(repo, b"main changed it too\n", "hash-object", "-w", "--stdin")
        tree = g.gout_in(repo, f"100644 blob {blob}\tREADME.md\n".encode(), "mktree")
        g.git(repo, "update-ref", "refs/heads/main", g.gout(repo, "commit-tree", tree, "-p", "main", "-m", "stub: main moved"))
    m = re.search(r"^stub-reply:[ \t]*(.*)$", item_text, re.MULTILINE)  # a hostile reply, for tests ("\\n" = newline)
    if m:
        return m.group(1).replace("\\n", "\n"), 100
    return f"(stub) built {item_id}, attempt {attempt}", 100


def checker_mode(item_text):
    mode = os.environ.get("FACTORY_STUB_CHECKER")
    if not mode:
        m = re.search(r"stub-checker:\s*(pass|fail|fail-once)", item_text)
        mode = m.group(1) if m else "pass"
    return mode


def checker(g, item_text, attempt, recipe="", kind="", diff=""):
    g.kinds.checker_prompt("stub", item_text, recipe, kind, diff)  # the same prompt a real checker gets
    mode = checker_mode(item_text)
    if mode == "fail" or (mode == "fail-once" and attempt == 1):
        return (
            "SEND BACK\n\n(stub) Done-when line 1 is not met: no proof found in the diff.",
            50,
        )
    return "PASS\n\n(stub) every Done-when line is met.", 50


def stage(g, item_id, item_text, attempt, recipe, kind, st, diff):
    """The fake agent stage (an area's ## Stages, item 24b): builds the same prompt a real one gets, then says PASS.
    Tests change what it says from outside (tests/stage_build.py wraps this function)."""
    g.kinds.stage_prompt(item_id, item_text, recipe, kind, st, diff)
    return f"PASS\n\n(stub) stage {st.name}: every check is met.", 50
