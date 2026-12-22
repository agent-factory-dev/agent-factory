"""factory status [<org>]"""

from lib.v1 import control

help = "is it paused, is the loop running, what did the last tick do, what is on the board ([<org>])"


def run(args):
    return control.command("status", lambda org, o: print("\n".join(control.status(org))), args)
