"""The `factory` command line: dispatches to one module per command in lib/v1/cmd/ (see lib/v1/cmd/__init__.py)."""

import importlib.util
import sys
from pathlib import Path

CMD_DIR = Path(__file__).resolve().parent / "cmd"


def discover(cmd_dir=None):
    """{command name: module} for every non-underscore .py file in the folder."""
    found = {}
    for f in sorted(Path(cmd_dir or CMD_DIR).glob("*.py")):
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
    cmds = discover(cmd_dir)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print("usage: factory <command> [args]\n\ncommands:", file=out)
        for name, mod in cmds.items():
            print(f"  {name:<16}{mod.help}", file=out)
        if not cmds:
            print("  (none yet)", file=out)
        return 0
    if argv[0] not in cmds:
        print(f"factory: unknown command {argv[0]!r}; known: {', '.join(cmds) or 'none'}", file=sys.stderr)
        return 2
    return int(cmds[argv[0]].run(argv[1:]) or 0)
