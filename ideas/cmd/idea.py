"""`factory idea file|search|show <org> ...`: one Idea into Inbox, the items like some new ideas, one item's text.

`file` signs in as the factory, as the site config says. `search` and `show` use the caller's own `gh` login, which stays inside `gh`,
and only read, so a Claude session of the owner (skills/braindump, skills/rethink) may run them: it sees the answer, never a token.
Neither reads a secret of the factory's, so nothing that a session types can make one be read.
A session does not run `file`: it writes a drop file (ideas/cmd/drop.py)."""

import argparse
import json
import sys
from pathlib import Path

from control import board_fields, config, contracts, ontology, site, status
from control.contracts import SOURCE, TARGET_REPO
from delivery.cmd.readiness import site_config
from github import issues, projects
from github.core import ConfigError, GHError
from github.owner import OwnerCore
from ideas import filing, triage

help = "file | search | show <org> ...: file an Idea into Inbox, find items like new ideas, read one item"


def _parser():
    p = argparse.ArgumentParser(prog="factory idea")
    actions = p.add_subparsers(dest="action", required=True)
    file = actions.add_parser("file", help="file one Idea into Inbox")
    file.add_argument("org")
    for name in ("title", "what", "why"):
        file.add_argument(f"--{name}", required=True)
    file.add_argument("--parent", help="the Dump or ticket it came from, e.g. factory-site.dump.12")
    file.add_argument("--target-repo", help="org/name")
    file.add_argument("--source", default=SOURCE.YOU, choices=list(ontology.default().sources))
    file.add_argument("--impact", type=int, help="1 (cosmetic) to 5 (critical); scores are kept only with source `you`")
    file.add_argument("--confidence", choices=contracts.CONFIDENCES)
    file.add_argument("--size", choices=contracts.SIZES)
    file.set_defaults(do=_file)
    search = actions.add_parser("search", help="the existing items most like each Idea of a draft; reads only")
    search.add_argument("org")
    search.add_argument("draft", help="a JSON file with `ideas`, as for `factory drop`")
    search.set_defaults(do=_search)
    show = actions.add_parser("show", help="one item: its Status, why it is there, its text and comments; reads only")
    show.add_argument("org")
    show.add_argument("number", type=int, help="the issue's number in the site repo")
    show.set_defaults(do=_show)
    return p


def run(args, core=None, out=None):
    a = _parser().parse_args(args)
    try:
        core = core or (site.Site(a.org).core() if a.do is _file else OwnerCore())
        text = a.do(filing.by_hand(a.org, core), a)
    except (GHError, ConfigError, site.SiteError, LookupError, OSError, ValueError) as e:
        print("\n".join([f"factory idea: {e}", *getattr(e, "__notes__", [])]), file=sys.stderr)
        return 1
    print(text, file=out or sys.stdout)
    return 0


def _file(ctx, a):
    scores = {"impact": a.impact, "confidence": a.confidence, "size": a.size}
    idea = {"title": a.title, "what": a.what, "why": a.why, "target_repo": a.target_repo, "scores": scores}
    return filing.file_idea(ctx, idea, a.source, a.parent)


def _search(ctx, a):
    """The rule is triage's (`near`), so the owner sees the items that triage will compare the idea with."""
    cfg = site_config(ctx.core, ctx.org)
    if not cfg or not cfg["triage"]:
        raise config.ConfigError(f"the site config of {ctx.org} is missing or has no `triage` group, which says what counts as alike")
    draft = json.loads(Path(a.draft).read_text(encoding="utf-8"))
    if not isinstance(draft, dict) or not isinstance(draft.get("ideas"), list):
        raise contracts.ContractError(f"{a.draft} has no list of `ideas`")
    ideas = [contracts.validate("idea", i) for i in draft["ideas"]]
    items, now = _items(ctx), ctx.now()
    out = []
    for idea in ideas:
        new = triage.Item(max(items, default=0) + 1, idea["title"], f"{idea['what']}\n\n{idea['why']}")
        out.append(idea["title"])
        found = triage.near(cfg, new, items, now)
        out += [f"  #{i.number} ({i.status}, {triage.similarity(new, i):.0%} alike) {i.title}" for i in found]
        out += [] if found else ["  nothing like it"]
    return "\n".join(out)


def _items(ctx):
    """{number: Item} of the site repo's issues that have a Status: the ones triage compares with."""
    repo, title = f"{ctx.org}/{filing.work_repo()}", board_fields.spec()["title"]
    board = next((p for p in projects.list_projects(ctx.core, ctx.org) if p["title"] == title and not p["closed"]), None)
    if board is None:
        raise LookupError(f"org {ctx.org} has no open project titled {title!r}")
    states = {
        c["issue"]["number"]: c["values"].get(status.STATUS) for c in projects.items(ctx.core, board["id"]) if c["issue"]["repo"] == repo
    }
    return {
        i["number"]: triage.Item(i["number"], i["title"], i["body"] or "", status=states[i["number"]], closed=i["closed_at"])
        for i in issues.list_all(ctx.core, repo)
        if states.get(i["number"])
    }


def _app_id(ctx):
    """The site's App, which the owner's login can tell the factory's comments by. None: the site has a machine user, or no config
    that can be read; the item is shown all the same."""
    try:
        cfg = site_config(ctx.core, ctx.org)
    except config.ConfigError:
        return None
    return cfg["app_id"] if cfg and cfg["identity"] == "app" else None


def _show(ctx, a):
    issue = issues.get(ctx.core, f"{ctx.org}/{filing.work_repo()}", a.number)
    kind = ((issue["type"] or {}).get("name") or "").lower()
    item = ontology.full_name(filing.work_repo(), kind if kind in ctx.onto.objects else "ticket", a.number)
    if isinstance(ctx.core, OwnerCore):
        ctx.core.app_id = _app_id(ctx)
    ending = (contracts.read_claim(ctx, item)[1] or {}).get("ending")
    fields = ctx.gh.get_fields(item)
    out = [f"{item}  {fields.get(status.STATUS) or 'not on the board'}", f"Target repo: {fields.get(TARGET_REPO) or 'not set'}"]
    if ending and ending["why"]:
        out.append(f"Last step: {ending['why']}")
    out += [f"# {issue['title']}", _plain(issue["body"])]
    said = issues.comments(ctx.core, *ctx.issue(item))
    records = {c["id"] for c in ctx.core.own(said) if contracts.parse_note(c["body"])}  # the factory's own, not shown
    for c in said:
        if c["id"] not in records and not c["body"].startswith(contracts.FORM_CHECK):
            out.append(f"--- comment ---\n{_plain(c['body'])}")
    return "\n\n".join(out)


def _plain(text):
    return contracts.without_marks(text) or "No text."
