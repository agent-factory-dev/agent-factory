"""The `factory` command line: one module per command, in the `cmd` folder of any of the six folders (control.FOLDERS).

A module has `help` (one line) and `run(args) -> int`; the file name is the command (`my_cmd.py` is `factory my-cmd`). Files starting
with `_` are not commands. Adding a file adds a command: no other edit."""

import importlib.util
import sys
from pathlib import Path

from control import FOLDERS
from lib import program

ROOT = Path(__file__).resolve().parent.parent


def discover(cmd_dir=None):
    """{command name: module} for every non-underscore .py file in the folder, or in all the `cmd` folders."""
    found = {}
    files = Path(cmd_dir).glob("*.py") if cmd_dir else (f for d in FOLDERS for f in (ROOT / d / "cmd").glob("*.py"))
    for f in sorted(files, key=lambda f: f.name):
        if f.name.startswith("_"):
            continue
        name = f.stem.replace("_", "-")
        spec = importlib.util.spec_from_file_location(f"factory_cmd_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod  # so a @dataclass in the file works
        spec.loader.exec_module(mod)
        for need in ("help", "run"):
            if not hasattr(mod, need):
                raise ValueError(f"{f}: a command module needs `{need}`")
        found[name] = mod
    return found


def main(argv, cmd_dir=None, out=None):
    out = out or sys.stdout
    if argv == ["--version"]:
        print(program.version(ROOT), file=out)
        return 0
    cmds = discover(cmd_dir)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print("usage: factory <command> [args] | --version\n\ncommands:", file=out)
        for name, mod in cmds.items():
            print(f"  {name:<16}{mod.help}", file=out)
        if not cmds:
            print("  (none yet)", file=out)
        return 0
    if argv[0] not in cmds:
        print(f"factory: unknown command {argv[0]!r}; known: {', '.join(cmds) or 'none'}", file=sys.stderr)
        return 2
    return int(cmds[argv[0]].run(argv[1:]) or 0)
