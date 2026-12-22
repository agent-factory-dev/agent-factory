"""factory start [<org>]"""

from lib.v1 import control

help = "work again from the next tick on: commits `paused: false` to the site config ([<org>])"


def run(args):
    return control.command("start", lambda org, o: print(control.set_paused(org, False)), args)
