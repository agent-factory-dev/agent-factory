"""factory run [<org>] [--once]"""

from lib.v1.control import loop, service

help = "the loop: read the config and the board, call the stages, every tick ([<org>] [--once])"


def run(args):
    return service.command("run", lambda org, o: loop.run(org, once=o.once), args, "--once")
