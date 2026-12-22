"""`factory dump file <org> --title ... [<path>]` files raw text (a file, or standard input) as a Dump in the org's work repo.

Run by hand; it signs in as the factory, as the site config says. File its Ideas with `factory idea file --parent work.dump.<number>`."""

import argparse
import sys
from pathlib import Path

from lib.v1.control import ontology, site
from lib.v1.control.contracts import SOURCE
from lib.v1.github.core import ConfigError, GHError
from lib.v1.ideas import filing

help = "file <org> --title T [<path>]: file raw text (or standard input) as a Dump"


def run(args, core=None, out=None, stdin=None):
    p = argparse.ArgumentParser(prog="factory dump")
    file = p.add_subparsers(dest="action", required=True).add_parser("file", help="file raw text as a Dump, off the board")
    file.add_argument("org")
    file.add_argument("path", nargs="?", help="the text file; standard input when left out")
    file.add_argument("--title", required=True)
    file.add_argument("--source", default=SOURCE.YOU, choices=list(ontology.default().sources))
    a = p.parse_args(args)
    try:
        text = Path(a.path).read_text(encoding="utf-8") if a.path else (stdin or sys.stdin).read()
        if not a.title.strip() or not text.strip():
            raise ValueError("a Dump needs a title and some text")
        item = filing.file_dump(filing.by_hand(a.org, core or site.Site(a.org).core()), a.title, text, a.source)
    except (GHError, ConfigError, site.SiteError, LookupError, OSError, ValueError) as e:
        print("\n".join([f"factory dump: {e}", *getattr(e, "__notes__", [])]), file=sys.stderr)
        return 1
    print(item, file=out or sys.stdout)
    return 0
