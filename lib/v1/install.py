"""Set up a site: `factory install <org>` (docs/v1/install.md). Runs as the org's owner, with their own `gh` login.

Order: owner steps, work repo, site config, board, access and readiness, loop service. Each part looks first and changes only what
is missing, so a run that was cut short or left steps by hand is simply run again. Without a working GitHub identity nothing is
changed. The Discord bot and the dead-man check are only reported: the loop runs without them, but tells nobody.
A new config is `paused: true`, so nothing is worked before `factory start`. An existing config is never edited.
"""

import plistlib
import re
import shlex
from pathlib import Path

from bot.core import read_json
from lib.v1 import config, control, loop, readiness, site
from lib.v1.boardbuild.fields import BoardError
from lib.v1.cmd import board
from lib.v1.gh import core, files
from lib.v1.gh.core import GHError
from lib.v1.gh.owner import OwnerCore

TEMPLATE = control.ROOT / "templates" / "v1" / "site-config.yaml"
APP = "app"  # config `identity`; the other is a machine user
MISSING = 404  # lint: ok HTTP not found
SERVER_ERROR = 500  # lint: ok HTTP
PAGE = 100  # lint: ok GitHub's largest page

# What only a person can do. docs/v1/install.md holds the same commands and addresses (tests/v1/test_install.py compares them).
PERMISSIONS = "Contents, Issues and Pull requests: read and write"
STEPS = {
    "app": (
        "Make the factory's GitHub App at https://github.com/organizations/{org}/settings/apps/new : webhook off; repository permissions "
        + PERMISSIONS
        + ", Checks and Commit statuses: read; organization permission Projects: read and write; only on this account. Then Install App, "
        "All repositories. Its App ID is on its settings page, the installation ID is the number that ends the installation page's "
        "address. {ids}"
    ),
    "app-ids-new": "Run this again with `--app-id <App ID> --installation-id <installation ID>`.",
    "app-ids-old": "Write both as `app_id` and `installation_id` in {config}",
    "app-key": (
        "On the App's settings page, generate a private key and store it: "
        '`security add-generic-password -U -s {item} -a {org} -w "$(cat <file>.pem)"`. Then delete the file.'
    ),
    "app-refused": "GitHub refuses the App's sign-in ({why}). Check `app_id`, `installation_id` and the key in the keychain item {item}.",
    "token": (
        "Make a GitHub account for the factory. Signed in as it, make a fine-grained token at "
        "https://github.com/settings/personal-access-tokens/new : resource owner {org}, all repositories, repository permissions "
        + PERMISSIONS
        + "; organization permission Projects: read and write. Store it (the command asks for it): "
        "`security add-generic-password -U -s {item} -a {org} -w`"
    ),
    "token-refused": (
        "GitHub refuses the machine user's token ({why}). Make a new one and store it: "
        "`security add-generic-password -U -s {item} -a {org} -w`"
    ),
    "member": "Invite {login} to the org at https://github.com/orgs/{org}/people , and accept the invitation signed in as {login}.",
    "app-repo": "The App is not installed on {repo}. Give it all repositories at https://github.com/organizations/{org}/settings/installations",
    "user-repo": "The machine user cannot write to {repo}. Give it the Write role at https://github.com/{repo}/settings/access",
    "board": (
        "The factory's identity cannot read the board ({why}). Give it the organization permission Projects: read and write; "
        "a machine user also needs the Write role in the project's settings."
    ),
    "repos": "Name at least one repo the factory may work in, under `enabled_repos` in {config}",
    "differs": "The site config exists and is not changed here, but these options differ from it: {keys}. Change them in {config}",
    "dead-man": (
        "Make a check at https://healthchecks.io with a period of {period} seconds that alerts you when the factory stops, and store its "
        "ping URL (the command asks for it): `security add-generic-password -U -s {item} -a {org} -w`. "
        "To go without: `dead_man_keychain_item: null` in {config}"
    ),
    "discord": (
        "Set up the Discord bot and do the clicks this prints: `FACTORY_BOT_HOME={home} bin/factory-bot setup --replace --guild <server ID> "
        "--owner <your user ID>`. If the bot already has a home elsewhere, link it instead: `ln -s <bot home> {home}`"
    ),
    "service": (
        "This Mac's loop service works for {other}, and there is one service per Mac. To give it to {org}: `bin/factory service install {org}`"
    ),
}


def _refused(e):
    """GitHub answered no (as opposed to: it could not be reached, or it is broken)."""
    return 0 < e.status < SERVER_ERROR


def new_config(o):
    """The template with this site's identity and repos. Paused, and with no public results page until the owner names one."""
    app = (o.identity or APP) == APP
    values = {"paused": "true", "identity": o.identity or APP, "results_repo": "null"}
    values |= {"app_id": o.app_id, "installation_id": o.installation_id} if app else {}
    text = TEMPLATE.read_text(encoding="utf-8")
    for key, value in values.items():
        if value is not None:
            text = re.sub(rf"^({key}: +)\S+", rf"\g<1>{value}", text, count=1, flags=re.MULTILINE)
    repos = "".join(f"\n  - {r}" for r in o.repo) or " []"
    return re.sub(r"^enabled_repos:(\n  - .*)+", f"enabled_repos:{repos}", text, count=1, flags=re.MULTILINE)


class Install:
    def __init__(self, org, options, owner=None, keychain=core.keychain_read):
        self.org, self.o, self.owner, self.keychain = org, options, owner or OwnerCore(), keychain
        self.work = f"{org}/{site.WORK_REPO}"
        self.site = site.Site(org)
        self.changes, self.steps = [], []

    def done(self, line):
        self.changes.append(line)
        print("done:", line, flush=True)

    def step(self, name, **values):
        where = f"https://github.com/{self.work}/blob/HEAD/{site.CONFIG_PATH}"
        self.steps.append(STEPS[name].format(org=self.org, config=where, **values))

    def run(self):
        """0 when the site is complete, 1 when steps are left for a person."""
        there = self._work_repo()
        text = files.read(self.owner, self.work, [site.CONFIG_PATH])[2][site.CONFIG_PATH] if there else None
        self.cfg = config.parse(text or new_config(self.o), site.CONFIG_PATH)
        self.app = self.cfg["identity"] == APP
        if text:
            self._differences()
        if not self._identity(new=not text):
            self._alerts()
            print("stopped before any change: the factory has no working GitHub identity yet")
            return self._end()
        if not there:
            body = {"name": site.WORK_REPO, "private": True, "auto_init": True, "description": "Ideas and tickets of the agent factory"}
            self.owner.rest("POST", f"/orgs/{self.org}/repos", body)
            self.done(f"create private repo {self.work}")
        if not text:
            branch, head, _ = files.read(self.owner, self.work, [])
            new = {site.CONFIG_PATH: new_config(self.o)}
            files.commit(self.owner, self.work, branch, head, new, "Site config, from the factory's template")
            self.done(f"write {site.CONFIG_PATH} in {self.work}")
        self._board()
        if self._access():
            self._service()
        self._alerts()
        return self._end()

    def _end(self):
        if not self.changes:
            print("no changes")
        if self.steps:
            print("left to do by hand, then run this again:")
            for i, step in enumerate(self.steps, 1):
                print(f"{i}. {step}")
            return 1
        if self.cfg["paused"]:
            print(f"{self.org} is set up and paused. To start the work: bin/factory start {self.org}")
        return 0

    def _work_repo(self):
        """Is it there? A public one stops the install: it would show every raw idea."""
        try:
            repo = self.owner.rest("GET", f"/repos/{self.work}")
        except GHError as e:
            if e.status == MISSING:
                return False
            raise
        if not repo["private"]:
            raise site.SiteError(
                f"{self.work} is public, and it holds raw ideas: make it private first (https://github.com/{self.work}/settings)"
            )
        return True

    def _differences(self):
        asked = {k: getattr(self.o, k) for k in ("identity", "app_id", "installation_id")}
        keys = [k for k, v in asked.items() if v is not None and v != self.cfg[k]]
        keys += ["enabled_repos"] * bool(set(self.o.repo) - set(self.cfg["enabled_repos"]))
        if keys:
            self.step("differs", keys=", ".join(keys))

    def _stored(self, item):
        try:
            return bool(self.keychain(item))
        except core.ConfigError:
            return False

    def _identity(self, new):
        """Can the factory sign in to GitHub? Notes a step for each thing that is missing."""
        before = len(self.steps)
        item = self.cfg["github"]["keychain_app_key" if self.app else "keychain_token"]
        if self.app and None in (self.cfg["app_id"], self.cfg["installation_id"]):
            self.step("app", ids=STEPS["app-ids-new"] if new else STEPS["app-ids-old"].format(config=f"{self.work}/{site.CONFIG_PATH}"))
        if not self._stored(item):
            self.step("app-key" if self.app else "token", item=item)
        if len(self.steps) > before:
            return False
        signed_in = self.site.core(self.cfg)
        try:
            login = None if signed_in.token() and self.app else signed_in.rest("GET", "/user")["login"]
        except (GHError, core.ConfigError) as e:
            if isinstance(e, GHError) and not _refused(e):
                raise
            self.step("app-refused" if self.app else "token-refused", item=item, why=e)
            return False
        if login:
            try:
                self.owner.rest("GET", f"/orgs/{self.org}/members/{login}")
            except GHError as e:
                if e.status != MISSING:
                    raise
                self.step("member", login=login)
                return False
        return True

    def _board(self):
        board._run(self.owner, self.org, True, self.done)
        left, steps = board._run(self.owner, self.org, False, lambda line: None)
        if left:
            raise BoardError(f"the board still differs after the build, run this again: {'; '.join(left)}")
        self.steps += steps

    def _installed_on(self):
        """The repos the App is installed on. It can read any public repo, so reading one proves nothing."""
        found, page = set(), 0
        while True:
            page += 1
            got = self.site.core(self.cfg).rest("GET", f"/installation/repositories?per_page={PAGE}&page={page}")["repositories"]
            found |= {r["full_name"].lower() for r in got}
            if len(got) < PAGE:
                return found

    def _role(self, repo):
        """(can the machine user read the repo, can it write to it)."""
        try:
            return True, self.site.core(self.cfg).rest("GET", f"/repos/{repo}")["permissions"]["push"]
        except GHError as e:
            if not _refused(e):
                raise
            return False, False

    def _access(self):
        """What the factory's own identity reaches: the repos (with their readiness) and the board. True when the loop can run."""
        signed_in, installed, seen = self.site.core(self.cfg), self._installed_on() if self.app else None, {}
        for repo in (self.work, *self.cfg["enabled_repos"]):
            seen[repo], writes = (repo.lower() in installed,) * 2 if self.app else self._role(repo)
            if not writes:
                self.step("app-repo" if self.app else "user-repo", repo=repo)
            if repo != self.work and seen[repo]:
                level = readiness.limit(readiness.measure(signed_in, repo), repo, self.cfg)
                print(f"readiness of {repo}: {level.level}, {level.why}")
        if not self.cfg["enabled_repos"]:
            self.step("repos")
        if not seen[self.work]:
            return False
        try:
            loop.board(self.site, self.cfg)
        except (GHError, site.SiteError) as e:
            if isinstance(e, GHError) and not _refused(e):
                raise
            self.step("board", why=e)
            return False
        return True

    def _service(self):
        """A job that is loaded and can run stays as it is, also when it runs from another checkout than this one."""
        plist = control.plist_path()
        if plist.is_file() and control.service_state()[1].startswith("loaded"):
            *_, program, _, other = plistlib.loads(plist.read_bytes())["ProgramArguments"]  # control.render_plist writes them
            if other != self.org:
                self.step("service", other=other)
                return
            if Path(program).is_file():
                return
        control.install(self.org)
        self.done(f"install the loop service, run from {control.ROOT}")

    def _alerts(self):
        item, home = self.cfg["dead_man_keychain_item"], site.home().parent / "bot"  # where the service looks, whatever this shell says
        if item and not self._stored(item):
            self.step("dead-man", item=item, period=2 * self.cfg["poll_seconds"])
        found = read_json(home / "bot.json") or {}
        if not all(found.get(k) for k in ("token", "guild", "owner")):
            self.step("discord", home=shlex.quote(str(home)))
