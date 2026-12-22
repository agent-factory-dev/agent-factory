"""factory pause [<org>]"""

from lib.v1.control import service

help = "stop doing work from the next tick on: commits `paused: true` to the site config ([<org>])"


def run(args):
    return service.command("pause", lambda org, o: print(service.set_paused(org, True)), args)
