"""Safe removal of a folder that a session wrote in. Standard library only."""

import os
import shutil
import sys


def remove_tree(path):
    """Delete a throwaway folder a builder wrote in (it may have chmod'ed things); never raises. A folder it could not
    enter is opened up (chmod) and the tree removed again; what still cannot be removed is left."""

    def fix(func, p, _exc):
        try:  # open up the folder and the entry; retry only the calls that take just a path (not os.open, os.scandir)
            for q in (os.path.dirname(p), p):  # never through a link: an agent's link must not change a file outside
                if not os.path.islink(q):
                    os.chmod(q, 0o700, follow_symlinks=False)
            if func in (os.rmdir, os.unlink, os.remove):
                func(p)
        except Exception:  # noqa: BLE001, S110  never raises: the second pass below, else the folder stays
            pass

    try:
        if os.path.islink(path):
            os.unlink(path)
        else:
            for _ in range(2):  # the first pass may only have opened up unreadable folders
                if os.path.lexists(path):
                    shutil.rmtree(path, **({"onexc": fix} if sys.version_info >= (3, 12) else {"onerror": fix}))
    except Exception:  # noqa: BLE001, S110
        pass
