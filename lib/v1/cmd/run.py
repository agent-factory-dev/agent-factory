"""factory run [<org>] [--once]"""

from lib.v1 import control, loop

help = "the loop: read the config and the board, call the stages, every tick ([<org>] [--once])"


def run(args):
    return control.command("run", lambda org, o: loop.run(org, once=o.once), args, "--once")
