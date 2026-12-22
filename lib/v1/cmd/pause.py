"""factory pause [<org>]"""

from lib.v1 import control

help = "stop doing work from the next tick on: commits `paused: true` to the site config ([<org>])"


def run(args):
    return control.command("pause", lambda org, o: print(control.set_paused(org, True)), args)
