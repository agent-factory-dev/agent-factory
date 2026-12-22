"""`factory install <org> [options]` sets up a site, or finishes one that is set up in part (lib/v1/setup/install.py). Run by the org's owner."""

import argparse
import sys

from lib.v1.control import config, ontology, site
from lib.v1.github import core
from lib.v1.setup import install
from lib.v1.setup.boardbuild.fields import BoardError

help = "<org> [options]: set up a site (work repo, config, board, loop service) and list what only a person can do; safe to repeat"


def run(args, **deps):
    p = argparse.ArgumentParser(prog="factory install", allow_abbrev=False, epilog="The options fill in a new site config only.")
    p.add_argument("org", help="the GitHub org")
    p.add_argument("--identity", choices=core.IDENTITIES, help=f"how the factory signs in to GitHub (default: {install.APP})")
    p.add_argument("--app-id", type=int, help="the GitHub App's ID")
    p.add_argument("--installation-id", type=int, help="the ID of the App's installation in the org")
    p.add_argument("--repo", action="append", default=[], metavar="OWNER/NAME", help="a repo the factory may work in; may be repeated")
    p.add_argument("--results-repo", metavar="OWNER/NAME", help="a repo that gets the public weekly results page (default: none)")
    o = p.parse_args(args)
    try:
        return install.Install(site.org_from(o.org), o, **deps).run()
    except (site.SiteError, config.ConfigError, core.GHError, core.ConfigError, BoardError, ontology.OntologyError, OSError) as e:
        print(f"factory install: {e}", file=sys.stderr)
        return 1
