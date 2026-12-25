"""`factory board build <org> [--dry-run]` makes the org's board and the site repo's issue forms match the ontology;
`factory board check <org>` only compares. Both run as the org owner, with their own gh login."""

import argparse
import sys
import time

from control import board_fields, ontology
from github.core import GHError
from github.owner import OwnerCore, steadily
from setup.boardbuild import fields, forms, views

help = "build <org> [--dry-run]: make the org's board match the ontology; check <org>: list what differs"


def _run(core, org, apply, say, creates=None):
    """(changes, steps by hand) of the whole build."""
    want, want_views = board_fields.spec(), views.spec()  # both read first: a mistake in them stops the build before it writes anything
    lines = fields.build(core, org, apply, want, say, creates)
    view_lines, steps = views.build(core, org, want["title"], apply, want_views, say, creates)
    return lines + view_lines + forms.build(core, f"{org}/{want['site-repo']}", apply, say), steps


def run(args, core=None, out=None, sleep=time.sleep):
    p = argparse.ArgumentParser(prog="factory board")
    actions = p.add_subparsers(dest="action", required=True)
    build = actions.add_parser("build", help="create or update the board, its views and the site repo's issue forms")
    build.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    check = actions.add_parser("check", help="change nothing; exit 0 when the live board matches, else 1 and each difference")
    for action in (build, check):
        action.add_argument("org")
    a = p.parse_args(args)
    out = out or sys.stdout
    checking = a.action == "check"
    dry = checking or a.dry_run
    verb = "differs, build would" if checking else "would" if dry else "done:"
    try:
        said = []  # over every try: a change made before GitHub failed is not found again

        def say(line):
            if line not in said:
                said.append(line)
                print(verb, line, file=out, flush=True)

        core = core or OwnerCore()
        creates = fields.Creates(said)
        lines, steps = steadily(lambda: _run(core, a.org, not dry, say, creates), said, sleep, (fields.Unsettled,))
        lines = said or lines
    except (GHError, fields.BoardError, ontology.OntologyError) as e:
        print(f"factory board: {e}", file=sys.stderr)
        return 1
    if not lines and not (checking and steps):
        print("the board matches" if checking else "no changes", file=out)
    if steps:
        print("by hand (GitHub's API cannot do these):", file=out)
        for i, step in enumerate(steps, 1):
            print(f"{i}. {step}", file=out)
    return int(checking and bool(lines or steps))
