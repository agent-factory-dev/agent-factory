"""`factory summary --week`: the results of the last 7 days, from this machine's event log."""

import argparse
import sys

from lib.v1 import telemetry
from lib.v1.contracts import utcnow

help = "--week: print the results of the last 7 days (this machine's event log)"


def run(args, out=None):
    p = argparse.ArgumentParser(prog="factory summary")
    p.add_argument("--week", action="store_true", required=True, help="the last 7 days")
    p.parse_args(args)
    now = utcnow()
    print(telemetry.markdown(telemetry.results(telemetry.read(), now - telemetry.WEEK, now)), end="", file=out or sys.stdout)
    return 0
