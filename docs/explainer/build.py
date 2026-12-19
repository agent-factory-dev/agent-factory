"""Build flow.json for the explainer page from core/ontology.yaml.
Run: python3 -I docs/explainer/build.py [out.json]   (rebuild after any change to the ontology or the text below).
Every stage, held reason, level and action name comes from the ontology; the text tables below must
cover exactly those names, or this fails (so the page cannot drift from the factory)."""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
spec = importlib.util.spec_from_file_location("ontology", ROOT / "core" / "ontology.py")
ont = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ont)
O = ont.load()

# name -> (plain meaning, actor that acts there)
STAGES = {
    "queued": ("The item file is waiting its turn.", "script"),
    "checking-item": ("A checker reads the item and asks: is it clear enough to build?", "checker"),
    "building": ("The builder works in its own copy and commits to the item's own branch.", "builder"),
    "checking-work": ("A second checker reads the item and the change, then says PASS or SEND BACK.", "checker"),
    "done": ("The change is finished: merged, or exported for the owner.", "script"),
    "sent-back": ("The checker found a gap, so the item goes back to the builder with notes.", "checker"),
    "held": ("The run stops and waits for a person. The reason says why.", "person"),
    "dropped": ("A person ended the item. Nothing more happens.", "person"),
}
REASONS = {
    "unclear": "The item is too vague to build; the owner must clarify it.",
    "sent-back-limit": "The checker sent it back too many times.",
    "needs-approval": "A red action is waiting for the owner to say yes.",
    "stuck": "A stage ran over its time limit, or a guard tripped.",
    "usage-limit": "The Claude plan's usage limit was hit; the item runs again after the reset.",
    "needs-login": "The area is not logged in to Claude; it runs again after a login.",
    "site-file-changed": "The area's factory.md changed since the owner approved it; the owner reads the change and types its hash to approve it.",
    "needs-review": "The checker is a person: they read the diff and run site-verdict pass or send-back with a reason.",
    "needs-person": "The builder is a person: they commit in their own clone (no agent can reach it), then run site-run.",
    "needs-stage": "The item reached one of the area's own person stages; the owner reads the change and approves that stage.",
    "scan-finding": "Before a push, the scan found something that must not go public (a home path, a secret, a denied word); nothing was pushed.",
    "pr-open": "The branch is pushed and its pull request is open; the owner merges it, and the next run marks the item done.",
    "pr-closed": "The pull request was closed without a merge.",
}
LEVELS = {
    "green": "Just do it; it is written in the record.",
    "amber": "Do it, and tell the owner in the run summary.",
    "red": "Stop. The item waits until the owner approves.",
}
ACTIONS = {
    "merge": "Join the item's branch into the area's own main.",
    "export": "Hand the branch to the owner's own repo.",
    "push": "Push the branch to the area repo's origin and open a pull request; the owner merges it.",
    "site-file-change": "A new factory.md. The owner reads it and types its hash.",
    "plugin-change": "A new plugin copy in the area. The owner types its tree hash.",
}
ACTORS = {
    "person": "The owner. Drops items in, answers questions, approves red actions; may also be the builder, checker or merger (settings roles.*).",
    "script": "The factory's script (site-run). Moves the item along; never changes code.",
    "builder": "An AI agent that builds and commits. It never merges, pushes or judges its own work.",
    "checker": "A different AI agent that reads and judges. It edits nothing.",
}
LAYOUT = [
    (
        "area/factory.md",
        "Committed with the area. The one file of words, conventions, deny paths, kinds, checks and approvals.",
    ),
    (
        "area/.factory/",
        "The area's own state on this machine: items, journals, locks, login, trusted copy. Not committed (git's exclude file); a moved or copied area refuses to run until it is rebound.",
    ),
    (
        "area/.factory/plugin/",
        "The area's pinned copy of the factory (plugin.lock: version, commit, tree hash). Its sessions load it and none can write it; it holds the floors. A changed copy refuses to run.",
    ),
    (
        "area/.factory/proposals/",
        "Friction proposals: what blocked a run (a refused command, tool or path, or an unclear hold), with a suggested factory.md change from a session without tools. Repeats add to a count. Never applied: the owner edits factory.md, then closes the proposal (site-proposals), which archives it.",
    ),
]
# Scenarios: (id, label, [(stage, note, extra)]). extra: held reason, action, or "kill".
SCEN = [
    (
        "clean",
        "Clean run",
        [
            ("queued", "The owner drops an item file in the inbox."),
            ("checking-item", "The checker finds it clear."),
            ("building", "The builder builds and commits."),
            ("checking-work", "The second checker says PASS."),
            ("done", "The script merges into the area's main.", {"action": "merge"}),
        ],
    ),
    (
        "sent-back",
        "Sent back once",
        [
            ("queued", "An item arrives."),
            ("checking-item", "The checker finds it clear."),
            ("building", "The builder builds."),
            ("checking-work", "The checker says SEND BACK, with notes."),
            ("sent-back", "The notes go back to the builder."),
            ("building", "The builder fixes it."),
            ("checking-work", "The checker says PASS."),
            ("done", "Merged.", {"action": "merge"}),
        ],
    ),
    (
        "red",
        "Red action waits for approval",
        [
            ("queued", "An item arrives from a repo the owner wants changes exported to."),
            ("checking-item", "Clear."),
            ("building", "Built."),
            ("checking-work", "PASS."),
            ("held", "Exporting is red, so the run stops and waits.", {"reason": "needs-approval", "action": "export"}),
            ("done", "The owner approves; the script exports the branch.", {"action": "export", "approve": 1}),
        ],
    ),
    (
        "site-file",
        "The area's file changed",
        [
            ("queued", "An item arrives, but factory.md on the trusted main differs from the approved one."),
            ("held", "Nothing runs until the owner reads the change and types its hash to approve it.", {"reason": "site-file-changed"}),
            ("queued", "The owner approves the new file; the item runs from where it was."),
        ],
    ),
    (
        "unclear",
        "Held unclear",
        [
            ("queued", "An item arrives."),
            ("checking-item", "The checker has questions it cannot answer alone."),
            (
                "held",
                "The item waits for the owner to clarify it. A proposal for factory.md is written too: quoted, never applied.",
                {"reason": "unclear"},
            ),
            ("queued", "The owner edits the item and clears the hold; it starts again."),
        ],
    ),
    (
        "person-checker",
        "A person is the checker",
        [
            ("queued", "An item arrives; the area's factory.md says roles.checker: person."),
            ("checking-item", "Clear."),
            ("building", "The builder builds."),
            ("held", "The diff waits for a person's verdict.", {"reason": "needs-review"}),
            ("sent-back", "The person runs site-verdict send-back with a reason; it goes to the builder as data."),
            ("building", "The builder fixes it."),
            ("held", "Waiting for the person again.", {"reason": "needs-review"}),
            ("done", "The person runs site-verdict pass, then site-run; merged.", {"action": "merge"}),
        ],
    ),
    (
        "person-builder",
        "A person is the builder",
        [
            ("queued", "An item arrives; roles.builder: person."),
            ("checking-item", "Clear."),
            ("held", "The factory makes the person's own clone; the person commits there.", {"reason": "needs-person"}),
            ("checking-work", "The person runs site-run; their commits come out as a checked bundle and the checker judges them."),
            ("done", "PASS, merged.", {"action": "merge"}),
        ],
    ),
    (
        "usage-limit",
        "Usage limit, then resumed",
        [
            ("queued", "Three items wait; the queue runner takes them one at a time."),
            ("checking-item", "Clear."),
            ("building", "The builder's session hits the plan's usage limit."),
            ("held", "Held until the reset; the queue stops, the next item waits.", {"reason": "usage-limit"}),
            ("building", "After the reset, the next queue run redoes the stage."),
            ("checking-work", "PASS."),
            ("done", "Merged; the queue goes on to the next item.", {"action": "merge"}),
        ],
    ),
    (
        "denied",
        "Touches a denied path",
        [
            ("queued", "An item arrives."),
            ("checking-item", "Clear."),
            ("building", "The builder also changes a file under a path the area denies (its Deny paths, or the core floor)."),
            ("checking-work", "git shows a denied path touched: a SEND BACK naming it, and a proposal (never applied)."),
            ("sent-back", "The path list goes back to the builder."),
            ("building", "The builder undoes that change."),
            ("checking-work", "Nothing denied is touched; the checker says PASS."),
            ("done", "Merged.", {"action": "merge"}),
        ],
    ),
    (
        "area-stages",
        "The area's own stages",
        [
            (
                "queued",
                "An item arrives. The area's factory.md adds two stages after checking-work: an agent design review, then a person's sign-off.",
            ),
            ("checking-item", "Clear."),
            ("building", "Built."),
            (
                "checking-work",
                "The checker says PASS. The area's own design-review stage (an agent) reads the diff with its own checks: PASS.",
            ),
            ("held", "The area's sign-off stage is a person's: the run stops and waits.", {"reason": "needs-stage"}),
            ("checking-work", "The owner approves the stage on that commit; the run goes on from there, nothing redone."),
            (
                "done",
                "Merged. Had the design review said SEND BACK, the item would go back to the builder like a checker's.",
                {"action": "merge"},
            ),
        ],
    ),
    (
        "killed",
        "Killed mid-build, then resumed",
        [
            ("queued", "An item arrives."),
            ("checking-item", "Clear."),
            ("building", "The builder is working. The journal says: building.", {"kill": 1}),
            ("building", "The next run reads the journal and redoes only the unfinished stage."),
            ("checking-work", "PASS."),
            ("done", "Merged.", {"action": "merge"}),
        ],
    ),
]

fail = []


def same(kind, have, want):
    if set(have) != set(want):
        fail.append(
            f"{kind}: text table and ontology differ: only in text {sorted(set(have) - set(want))}, only in ontology {sorted(set(want) - set(have))}"
        )


same("stages", STAGES, O["stages"])
same("held_reasons", REASONS, O["held_reasons"])
same("levels", LEVELS, O["levels"])
same("actions", ACTIONS, O["actions"])
for sid, _, steps in SCEN:
    for st in steps:
        x = st[2] if len(st) > 2 else {}
        if st[0] not in O["stages"]:
            fail.append(f"scenario {sid}: unknown stage {st[0]}")
        if "reason" in x and x["reason"] not in O["held_reasons"]:
            fail.append(f"scenario {sid}: unknown reason {x['reason']}")
        if "action" in x and x["action"] not in O["actions"]:
            fail.append(f"scenario {sid}: unknown action {x['action']}")
if fail:
    sys.exit("explainer build FAILED:\n  " + "\n  ".join(fail))

flow = {
    "stages": [{"name": n, "lane": n in O["lanes"], "meaning": STAGES[n][0], "actor": STAGES[n][1]} for n in O["stages"]],
    "held_reasons": [{"name": n, "meaning": REASONS[n]} for n in O["held_reasons"]],
    "levels": [{"name": n, "meaning": LEVELS[n]} for n in O["levels"]],
    "actions": [{"name": n, "level": lv, "meaning": ACTIONS[n]} for n, lv in O["actions"].items()],
    "floors": O["floors"],
    "deny_paths": O["deny_paths"],
    "actors": [{"name": n, "meaning": m} for n, m in ACTORS.items()],
    "layout": [{"path": p, "meaning": m} for p, m in LAYOUT],
    "scenarios": [
        {"id": sid, "label": lab, "steps": [{"stage": s[0], "note": s[1], **(s[2] if len(s) > 2 else {})} for s in steps]}
        for sid, lab, steps in SCEN
    ],
}
out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("flow.json")
out.write_text(json.dumps(flow, indent=1) + "\n", encoding="utf-8")
print("wrote", out)
