"""factory service install [<org>] [--no-load] | status | stop"""

import sys

from lib.v1 import control

help = "the launchd job that keeps `factory run` alive (install [<org>] [--no-load] | status | stop)"


def run(args):
    sub, rest = (args[0], args[1:]) if args else ("", [])
    if sub == "install":
        return control.command("service install", lambda org, o: control.install(org, load=not o.no_load), rest, "--no-load")
    if rest:
        sub = ""  # status and stop take nothing: `stop --help` must not stop
    if sub == "status":
        up, line = control.service_state()
        print(line)
        return 0 if up else 1
    if sub == "stop":
        return control.stop()
    print("usage: factory service install [<org>] [--no-load] | status | stop", file=sys.stderr)
    return 2
