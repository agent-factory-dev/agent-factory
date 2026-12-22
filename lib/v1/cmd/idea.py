"""`factory idea file <org> --title ... --what ... --why ...` files one Idea in the org's work repo, in Inbox.

Run by hand, as the caller's own `gh` login. A Claude session does not run it: it writes a drop file (lib/v1/stages/dropfolder.py)."""

import argparse
import sys

from lib.v1 import contracts, filing, ontology
from lib.v1.contracts import SOURCE
from lib.v1.gh.core import GHError
from lib.v1.gh.owner import OwnerCore

help = "file <org> --title T --what W --why Y: file one Idea into Inbox"


def run(args, core=None, out=None):
    p = argparse.ArgumentParser(prog="factory idea")
    file = p.add_subparsers(dest="action", required=True).add_parser("file", help="file one Idea into Inbox")
    file.add_argument("org")
    for name in ("title", "what", "why"):
        file.add_argument(f"--{name}", required=True)
    file.add_argument("--parent", help="the Dump or ticket it came from, e.g. work.dump.12")
    file.add_argument("--target-repo", help="org/name")
    file.add_argument("--source", default=SOURCE.YOU, choices=list(ontology.default().sources))
    file.add_argument("--impact", type=int, help="1 (cosmetic) to 5 (critical); scores are kept only with source `you`")
    file.add_argument("--confidence", choices=contracts.CONFIDENCES)
    file.add_argument("--size", choices=contracts.SIZES)
    a = p.parse_args(args)
    scores = {"impact": a.impact, "confidence": a.confidence, "size": a.size}
    idea = {"title": a.title, "what": a.what, "why": a.why, "target_repo": a.target_repo, "scores": scores}
    try:
        item = contracts.file_idea(filing.by_hand(a.org, core or OwnerCore()), idea, a.source, a.parent)
    except (GHError, LookupError, ValueError) as e:
        print("\n".join([f"factory idea: {e}", *getattr(e, "__notes__", [])]), file=sys.stderr)
        return 1
    print(item, file=out or sys.stdout)
    return 0
