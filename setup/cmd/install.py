"""`factory install <org> [options]` sets up a site, or finishes one that is set up in part (setup/install.py). Run by the org's owner."""

import argparse
import sys
import time

from control import config, ontology, site
from github import core, owner
from setup import install
from setup.boardbuild.fields import BoardError, Creates, Unsettled

help = "<org> [options]: set up a site (site repo, config, board, loop service) and list what only a person can do; safe to repeat"
KNOWN = (site.SiteError, config.ConfigError, core.GHError, core.ConfigError, BoardError, ontology.OntologyError, OSError)


def run(args, sleep=time.sleep, **deps):
    p = argparse.ArgumentParser(prog="factory install", allow_abbrev=False, epilog="The options fill in a new site config only.")
    p.add_argument("org", help="the GitHub org")
    p.add_argument("--identity", choices=core.IDENTITIES, help=f"how the factory signs in to GitHub (default: {install.APP})")
    p.add_argument("--app-id", type=int, help="the GitHub App's ID")
    p.add_argument("--installation-id", type=int, help="the ID of the App's installation in the org")
    p.add_argument("--repo", action="append", default=[], metavar="OWNER/NAME", help="a repo the factory may work in; may be repeated")
    p.add_argument("--results-repo", metavar="OWNER/NAME", help="a repo that gets the public weekly results page (default: none)")
    o = p.parse_args(args)
    changes, told, latest = [], set(), None  # what an earlier try changed counts for this run too
    creates = Creates(changes)

    def once():
        nonlocal latest
        latest = None
        latest = install.Install(site.org_from(o.org), o, changes=changes, creates=creates, told=told, **deps)
        return latest.run()

    try:
        return owner.steadily(once, changes, sleep, (Unsettled,))
    except Exception as e:
        if latest:
            latest.list_steps()
        if not isinstance(e, KNOWN):
            raise
        print(f"factory install: {e}", file=sys.stderr)
        return 1
