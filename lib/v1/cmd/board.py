"""`factory board build <org> [--dry-run]`: make the org's board match the ontology. Runs as the org owner, with their own gh login."""

import argparse
import sys

from lib.v1 import ontology
from lib.v1.boardbuild import fields
from lib.v1.gh.core import GHError
from lib.v1.gh.owner import OwnerCore

help = "build <org> [--dry-run]: make the org's board match the ontology"


def run(args, core=None, out=None):
    p = argparse.ArgumentParser(prog="factory board")
    build = p.add_subparsers(dest="action", required=True).add_parser("build", help="create or update the board")
    build.add_argument("org")
    build.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    a = p.parse_args(args)
    out = out or sys.stdout
    try:
        verb = "would" if a.dry_run else "done:"
        lines = fields.build(core or OwnerCore(), a.org, apply=not a.dry_run, say=lambda line: print(verb, line, file=out, flush=True))
    except (GHError, fields.BoardError, ontology.OntologyError) as e:
        print(f"factory board: {e}", file=sys.stderr)
        return 1
    if not lines:
        print("no changes", file=out)
    return 0
