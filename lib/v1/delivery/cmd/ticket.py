"""`factory ticket file <org> --title T --type Fix --priority p2 --size S [<path>]`: a hand-written ticket, straight into Ready.

The text (a file, or standard input) has a `### <section>` heading for each section of its job type (core/ontology-v1/jobtypes.yaml).
Under `### Done when`, each line reads `- [ ] <what is true> (verify: <test|command|file|url|review>: <how>)`. The builder's PR carries
the text, and that PR may be public.
The Ready gate (lib/v1/delivery/gate.py) runs first: a ticket it refuses is not filed, and every reason is printed. So the line from Ready to
Done can be fed with refinement off. Run by hand; it signs in as the factory, as the site config says. No Claude session runs it:
agents file Ideas, never tickets."""

import argparse
import sys
from pathlib import Path

from lib.v1 import github
from lib.v1.control import board_fields, contracts, ontology, site
from lib.v1.control.contracts import JOB, PRIORITY, SIZE, SOURCE, SOURCE_FIELD, STATE, TARGET_REPO
from lib.v1.delivery import gate
from lib.v1.delivery.cmd.readiness import site_config
from lib.v1.github import issues
from lib.v1.github.core import ConfigError, GHError

help = "file <org> --title T --type J --priority P --size S [<path>]: file a hand-written ticket into Ready, through the Ready gate"


def _parser():
    p = argparse.ArgumentParser(prog="factory ticket")
    file = p.add_subparsers(dest="action", required=True).add_parser("file", help="file a hand-written ticket into Ready")
    file.add_argument("org")
    file.add_argument("path", nargs="?", help="the text file; standard input when left out")
    file.add_argument("--title", required=True)
    file.add_argument("--type", required=True, choices=[j for j in ontology.default().jobtypes if j not in (JOB.DUMP, JOB.IDEA)])
    file.add_argument("--priority", required=True, choices=board_fields.spec()["issue-fields"][PRIORITY]["options"])
    file.add_argument("--size", required=True, choices=contracts.SIZES)
    file.add_argument("--target-repo", help="org/name; may be left out when the site config enables only one")
    return p


def run(args, core=None, out=None, stdin=None):
    a = _parser().parse_args(args)
    try:
        text = Path(a.path).read_text(encoding="utf-8") if a.path else (stdin or sys.stdin).read()
        if not a.title.strip():
            raise ValueError("a ticket needs a title")
        core = core or site.Site(a.org).core()
        cfg = site_config(core, a.org)
        if cfg is None:
            raise site.SiteError(f"{a.org} has no site config, which says what the Ready gate asks for")
        github.connect(core, a.org, board_fields.spec()["title"])
        item = _file(contracts.Ctx(org=a.org, cfg=cfg, core=core, read_board=list), a, text)
    except (GHError, ConfigError, site.SiteError, LookupError, OSError, ValueError) as e:
        print("\n".join([f"factory ticket: {e}", *getattr(e, "__notes__", [])]), file=sys.stderr)
        return 1
    print(item, file=out or sys.stdout)
    return 0


def _file(ctx, a, text):
    enabled, kind = ctx.cfg["enabled_repos"], ctx.onto.jobtypes[a.type]["github-type"]
    target = a.target_repo or (enabled[0] if len(enabled) == 1 else None)
    fields = {SOURCE_FIELD: SOURCE.YOU, PRIORITY: a.priority, SIZE: a.size, TARGET_REPO: target}
    found = gate.check(ctx, kind, text, fields)
    if found:
        raise ValueError("\n- ".join(["the Ready gate refuses it, so nothing was filed:", *found]))
    issue = issues.create(ctx.core, f"{ctx.org}/{site.WORK_REPO}", a.title, text, kind)
    item = ontology.full_name(site.WORK_REPO, "ticket", issue["number"])
    try:
        ctx.write_fields(item, fields)
        ctx.move(item, STATE.READY, "written by hand, passed the Ready gate", via=gate.STEP)
    except Exception as e:  # running the command again would open a second one
        e.add_note(f"{item} was opened but not finished: {issue['html_url']}")
        raise
    return item
