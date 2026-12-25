"""docs/uninstall.md against what the code of `factory install` and of the loop it starts makes, so that a new thing without a
removal step fails. Run: `tests/run-all.sh --noclaude v1_uninstall`.

A thing has a removal step when its name is code in the first cell of a table row that also says how to take it out and what
happens if it is left. Where two things could share a name, the cell must also say which kind it is. The names come from a run of the installer on the fake GitHub, from the bot's channel code on a fake
Discord and, for what only a running loop makes, from the source.
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from control import board_fields, config, service
from delivery import session
from github import fields, hierarchy
from lib import notify
from reports.stages import weekly
from setup import install
from tests.factory.test_install import APP, DOC, MACHINE, ORG, PATH, WORK, world

PAGE = (ROOT / "docs" / "uninstall.md").read_text(encoding="utf-8")
HEADER = "| What | Take it out | If it is left |"

# The installer's steps for a person, and what the person makes in each. A step that is not here fails the test.
STEPS = {
    "app": ["GitHub App", "App installation"],
    "app-ids-new": [],
    "app-ids-old": [],
    "app-key": ["agent-factory-app-key-<org>"],
    "app-refused": [],
    "claude-program": ["Claude Code"],
    "home-python3": ["Homebrew Python"],
    "home-git": ["Command Line Tools"],
    "uv": ["uv"],
    "claude": ["agent-factory-claude-token"],
    "token": ["machine user", "machine user token", "agent-factory-machine-user-<org>"],
    "token-refused": [],
    "member": ["machine user"],
    "app-permissions": [],
    "app-repo": ["App installation"],
    "user-repo": ["Write role"],
    "board": [],
    "board-role": ["Write role"],
    "readiness": [],
    "repos-new": [],
    "repos": [],
    "differs": [],
    "dead-man": ["healthchecks.io check", "Discord integration", "agent-factory-healthchecks-<org>"],
    "dead-man-without": [],
    "discord": ["Discord bot", "Discord application", "bot"],
    "discord-mode": [],
    "service": [],
}

CODE = ("bot", "control", "delivery", "github", "ideas", "lib", "reports", "setup")

# A folder under the factory's home, as the code writes it: `ctx.home / "v1" / "sessions"`, `site.home().parent / "bot"`.
# `site.home()`, and `home()` inside control/site.py, are <home>/v1.
UNDER_HOME = re.compile(
    r"""(?<![\w.])(site\.home\(\)\.parent|site\.home\(\)|home\(\)|(?:contracts\.)?factory_home\(\)|Path\(home\)|(?:ctx\.|self\.)?home)((?:\s*/\s*"[^"]+")+)"""
)


# Paths the scan finds that neither `factory install` nor the loop makes. Any other path needs a removal step.
NOT_OF_A_SITE = {
    "starter": "the project tool (docs/projects.md)",
    "projects.json": "the project tool",
    "notify.log": "lib/notify.py's log notifier, which no code of a site calls",
    ".local/bin/uv": "the user's own uv, only looked for",
    ".cargo/bin/uv": "the same",
}


def code():
    return [file for folder in CODE for file in (ROOT / folder).rglob("*.py")]


def removals(kind="", page=PAGE):
    """The names that have a removal step, in the rows whose first cell names the kind of thing."""
    names, table = set(), False
    for line in page.splitlines():
        if line == HEADER:
            table = True
        elif not line.startswith("|"):
            table = False
        elif table and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            assert len(cells) == 3 and all(cells), f"a row needs a name, a way out and what happens if it is left: {line}"
            if kind in cells[0]:
                names |= set(re.findall(r"`([^`]+)`", cells[0]))
    return names


def covered(made, kind=""):
    assert made, "nothing was found to compare: the test no longer sees what the code makes"
    missing = sorted(set(made) - removals(kind))
    assert not missing, f"docs/uninstall.md has no removal step for {kind or 'the'}: {', '.join(missing)}"


def covered_by_kind(made):
    for kind in {kind for kind, _ in made}:
        covered({name for k, name in made if k == kind}, kind)


def record(w):
    """Every write to GitHub from now on, as (GraphQL mutation or REST method and path, its input)."""
    seen, real = [], w.server._handle

    def spy(method, path, query, headers, raw):
        body = json.loads(raw) if raw else {}
        if path == "/graphql":
            if found := re.match(r"\s*mutation (\w+)", body["query"]):
                seen.append((found[1], body["variables"]["input"]))
        elif method != "GET" and not path.endswith("/access_tokens"):  # an installation token is gone within the hour
            seen.append((f"{method} {path}", body))
        return real(method, path, query, headers, raw)

    w.server._handle = spy
    return seen


def named(w, what, body):
    """(kind, name) of all that one write makes or changes. A write that is not listed here fails: give the thing a removal step
    on the page first, then list the write."""
    server = w.server
    issue_fields = server.issue_fields.get(ORG, [])
    projects = server.projects.values()
    if what == f"POST /orgs/{ORG}/repos":
        return [("site repo", body["name"])]
    if what == "CommitFiles":
        return [("", a["path"]) for a in body["fileChanges"]["additions"]]
    if re.fullmatch(rf"POST /orgs/{ORG}/issue-types|PUT /orgs/{ORG}/issue-types/\w+", what):
        return [("issue type", body["name"])]
    if what == f"POST /orgs/{ORG}/issue-fields":
        return [("issue field", body["name"])]
    if found := re.fullmatch(rf"PATCH /orgs/{ORG}/issue-fields/(\w+)", what):
        return [("issue field", next(f["name"] for f in issue_fields if str(f["id"]) == found[1]))]
    if what == "CreateProject":
        return [("the project", body["title"])]
    if what == "CreateField":
        return [("project field", body["name"])]
    if what == "UpdateField":
        return [("options", next(p["fields"][body["fieldId"]]["name"] for p in projects if body["fieldId"] in p["fields"]))]
    if what == "ShowIssueField":
        return [("issue field", next(f["name"] for f in issue_fields if f["node_id"] == body["issueFieldId"]))]
    if re.fullmatch(rf"POST /orgs/{ORG}/projectsV2/\d+/views", what):
        return [("views", body["name"])]
    if what == "UpdateView":
        return [("views", next(v["name"] for p in projects for v in p["views"] if v["id"] == body["viewId"]))]
    raise AssertionError(f"the installer writes something with no removal step: {what}")


def test_all_that_the_installer_writes_to_github_has_a_removal_step():
    for options in (APP, MACHINE):
        with world() as w:
            seen = record(w)
            _, out, err = w.install(*options)
            assert not err
            assert "turn it off" in out  # GitHub's own project workflows, which a person turns off
            covered(["Built-in workflows"])
            made = {n for what, body in seen for n in named(w, what, body)}
            want = board_fields.spec()
            names = {n for _, n in made}
            assert {"factory-site", PATH, want["title"], "Status", *want["types"], *want["issue-fields"], *want["project-fields"]} <= names
            covered_by_kind(made)


def test_all_that_the_installer_changes_in_an_org_has_a_removal_step():
    with world() as w:  # an org with GitHub's own types and Priority field, then a board someone has edited
        for name in ("Bug", "Feature"):
            hierarchy.ensure_type(w.owner, ORG, name, "GitHub's own words")
        fields.create_issue_field(w.owner, ORG, "Priority", "single_select", ["Urgent", "High", "Medium", "Low"], "GitHub's own words")
        seen = record(w)
        w.install(*APP)
        for project in w.server.projects.values():
            project["views"][0]["filter"] = "edited"
        assert not w.install()[2]
        writes = [what for what, _ in seen]
        for kind in ("PUT /orgs/lab/issue-types/", "PATCH /orgs/lab/issue-fields/", "UpdateView"):
            assert any(what.startswith(kind) for what in writes), f"no write of the kind {kind}"
        covered_by_kind({n for what, body in seen for n in named(w, what, body)})


def test_all_that_the_installer_puts_on_the_mac_has_a_removal_step():
    with world() as w:
        user, real = w.home / "user", os.environ["HOME"]  # so that a write anywhere under ~ is seen too
        user.mkdir()
        before = {p.relative_to(w.home) for p in w.home.rglob("*")}  # the bot's folder and ~ are the test's own
        os.environ["HOME"] = str(user)
        try:
            w.install(*APP)
        finally:
            os.environ["HOME"] = real
        new = [p.relative_to(w.home).parts for p in w.home.rglob("*") if p.relative_to(w.home) not in before]
        made = {"/".join(p[: 2 if p[0] == "v1" else 1]) for p in new if p[0] != "agents" and p != ("v1",)}
        assert {"v1/config", "v1/service", "logs"} <= made, made
        assert service.plist_path().parent == w.home / "agents"
        covered(made | {p.name for p in (w.home / "agents").iterdir()} | {service.LABEL})


def test_every_folder_the_code_uses_under_the_factory_home_has_a_removal_step():
    made = set()
    for file in code():
        for base, rest in UNDER_HOME.findall(file.read_text(encoding="utf-8")):
            parts = re.findall(r'"([^"]+)"', rest)
            if base == "site.home()" or (base == "home()" and file == ROOT / "control" / "site.py"):
                parts = ["v1", *parts]
            made.add("/".join(parts[: 2 if parts[0] == "v1" else 1]))
    made.discard("v1")  # site.py's own definition of <home>/v1
    made -= set(NOT_OF_A_SITE)
    assert {"v1/sessions", "v1/areas", "v1/discord", "v1/machine", "v1/locks", "events", "drop", "bot"} <= made, made
    covered(made)


def keychain_items(settings):
    for key, value in settings.items():
        if isinstance(value, dict):
            yield from keychain_items(value)
        elif "keychain" in key:
            yield value


def test_every_keychain_item_has_a_removal_step():
    with world() as w:
        w.install(*APP)
        items = set(keychain_items(config.parse(w.server.repos[WORK][PATH])))
    assert len(items) == 3 and all(i.endswith(f"-{ORG}") for i in items), items
    covered({i.removesuffix(ORG) + "<org>" for i in items} | {session.CLAUDE_ITEM})


def test_every_keychain_item_that_the_code_names_itself_has_a_removal_step():
    found = {n for file in code() for n in re.findall(r"""["'](agent-factory-[a-z-]+)["']""", file.read_text(encoding="utf-8"))}
    assert session.CLAUDE_ITEM in found, found
    covered(found)


def test_every_step_the_installer_gives_a_person_is_accounted_for():
    assert set(STEPS) == set(install.STEPS), "say in STEPS what a person makes in the new or removed step"
    covered({n for made in STEPS.values() for n in made})
    covered(["machine user"], "GitHub account")  # the person makes it, not only its membership


def test_every_login_scope_the_guide_asks_for_is_named():
    scopes = re.search(r"gh auth refresh -s ([\w:,]+)", DOC)[1].split(",")
    covered(scopes)


def test_what_the_bot_makes_in_discord_has_a_removal_step():
    with world() as w:
        w.install(*APP)
        names = config.parse(w.server.repos[WORK][PATH])["discord"]
    calls, real = [], notify.discord_call

    def discord(method, url, payload=None, *args, **kwargs):
        calls.append((method, url.removeprefix(notify.BOT_API), payload))
        if method == "GET":
            return json.dumps([{"id": "1", "name": "general", "type": notify.TEXT_CHANNEL, "position": 0}])
        return json.dumps({"id": str(len(calls) + 1), **(payload if isinstance(payload, dict) else {})})

    notify.discord_call = discord
    try:
        channels = notify.SiteChannels("token", 7, ORG, {**names, "archive": ["general"]})
        channels.tidy()
        for kind in notify.CHANNELS:
            channels.send(kind, "text", kind)
    finally:
        notify.discord_call = real
    made = set()
    for method, path, payload in calls:
        if (method, path) == ("POST", "/guilds/7/channels"):
            kind = "category" if payload["type"] == notify.CATEGORY else "channel"
            made.add((kind, "<org>" if payload["name"] == ORG else payload["name"]))
        elif method == "PATCH" and path == "/channels/1":  # an old channel is moved
            made.add(("category", names["archive_category"]))
        elif not (method == "GET" or path.endswith("/messages") or (method, path) == ("PATCH", "/guilds/7/channels")):
            raise AssertionError(f"the bot does something in Discord with no removal step: {method} {path}")
    assert {"<org>", "needs-you", "daily", "controls", "Archive"} <= {n for _, n in made}, made
    covered_by_kind(made)


def test_what_the_loop_adds_to_a_repo_has_a_removal_step():
    covered({weekly.PAGE, f"{weekly.BRANCH}<date>", "factory/<number>"})
    assert "projects.add_item(" in (ROOT / "github" / "client.py").read_text(encoding="utf-8")  # the loop puts tickets on the board
    covered({"Items"}, "project that is kept")
    assert 'f"factory/{key(' in (ROOT / "delivery" / "claim.py").read_text(encoding="utf-8"), "the builder's branch has a new name"


def test_a_new_thing_without_a_removal_step_fails():
    spec, real = board_fields.spec(), board_fields.spec
    more = {**spec, "issue-fields": {**spec["issue-fields"], "Queue": {"type": "text", "meaning": "New.", "options": None, "was": {}}}}
    board_fields.spec = lambda *_: more
    try:
        test_all_that_the_installer_writes_to_github_has_a_removal_step()
    except AssertionError as e:
        assert "no removal step for issue field: Queue" in str(e), e  # `Queue` is a view's name too
    else:
        raise AssertionError("a new issue field passed without a removal step")
    finally:
        board_fields.spec = real


if __name__ == "__main__":
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                bad = 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(bad)
