"""factory status [<org>]"""

from lib.v1.control import service

help = "is it paused, is the loop running, what did the last tick do, what is on the board ([<org>])"


def run(args):
    return service.command("status", lambda org, o: print("\n".join(service.status(org))), args)
