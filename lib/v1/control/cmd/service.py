"""factory service install [<org>] [--commit <commit>] [--no-load] | status | stop"""

import sys

from lib.v1.control import service

help = "the launchd job that keeps `factory run` alive (install [<org>] [--commit <commit>] [--no-load] | status | stop)"


def run(args):
    sub, rest = (args[0], args[1:]) if args else ("", [])
    if sub == "install":
        return service.command(
            "service install", lambda org, o: service.install(org, not o.no_load, o.commit), rest, "--no-load", values=("--commit",)
        )
    if rest:
        sub = ""  # status and stop take nothing: `stop --help` must not stop
    if sub == "status":
        up, line = service.service_state()
        print(line)
        return 0 if up else 1
    if sub == "stop":
        return service.stop()
    print("usage: factory service install [<org>] [--commit <commit>] [--no-load] | status | stop", file=sys.stderr)
    return 2
