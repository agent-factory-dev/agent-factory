"""factory start [<org>]"""

from lib.v1.control import service

help = "work again from the next tick on: commits `paused: false` to the site config ([<org>])"


def run(args):
    return service.command("start", lambda org, o: print(service.set_paused(org, False)), args)
