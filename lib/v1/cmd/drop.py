"""`factory drop <draft.json> [--text <file>]` hands the result of a /braindump or /rethink session to the factory: it checks the
draft (the drop-file shape of lib/v1/contracts.py) and puts it in the drop folder. The loop files it on its next tick.

It asks GitHub nothing and needs no login, so a Claude session may run it. A draft that is refused leaves nothing in the folder.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from lib.v1 import contracts, filing

help = "<draft.json> [--text FILE]: check a /braindump or /rethink result and put it in the drop folder"


def _name(folder, data):
    """A braindump: the same draft gets the same name, so handing it in twice files it once. A verdict: one name per item, so a new
    one replaces one that is still waiting. A name that can no longer be used gets a number."""
    if data["kind"] == filing.RETHINK:
        repo, number = contracts.key(data["item"])
        first, used = f"{data['kind']}-{repo}-{number}", ("done", "bad")
    else:
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()[:12]
        first, used = f"{data['kind']}-{digest}", ("bad",)
    name, n = first, 0
    while any((folder / at / f"{name}.json").exists() for at in used):
        n += 1
        name = f"{first}-{n}"
    return name


def _read(draft, text):
    data = json.loads(Path(draft).read_text(encoding="utf-8"))
    if text:
        if not isinstance(data, dict) or not isinstance(data.get("dump"), dict):
            raise ValueError("--text goes with a draft that has a dump")
        data["dump"]["text"] = Path(text).read_text(encoding="utf-8")
    data = contracts.validate("drop-file", data)
    if data["parent"]:
        raise ValueError("a draft with a parent comes from the factory's own code, not from here")
    return data


def run(args, out=None):
    p = argparse.ArgumentParser(prog="factory drop")
    p.add_argument("draft", help="the JSON file")
    p.add_argument("--text", metavar="FILE", help="the raw text of a braindump: becomes dump.text, word for word")
    a = p.parse_args(args)
    home = contracts.factory_home()
    try:
        data = _read(a.draft, a.text)
        name = _name(home / "drop", data)
        path = contracts.drop(home, name, filing.check_drop(name, data))
    except (OSError, ValueError, RecursionError) as e:
        print(f"factory drop: {e}", file=sys.stderr)
        return 1
    filed = path.parent != home / "drop"
    print(f"{'filed before' if filed else 'waiting for the next tick'}: {path}", file=out or sys.stdout)
    return 0
