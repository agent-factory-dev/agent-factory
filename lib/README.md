# lib/: shared helpers

Small modules used by more than one part of the program: by the six folders of the factory (`control/`, `delivery/` and the rest) and by the project tool (`bin/factory-project`, [docs/projects.md](../docs/projects.md)). Nothing here is a part of its own.

| File | What it does |
|---|---|
| `area.py` | Where the state of a repository's working folder on this Mac is kept |
| `claude_result.py` | Reads what a Claude session printed |
| `denypaths.py` | The paths a builder may not change |
| `egress.py` | The one way to the network while a repository's packages are installed |
| `items.py` | The folder of one item of work, and safe removal of folders |
| `lock.py` | A file lock, so that one process at a time works on a thing |
| `notify.py` | Discord messages |
| `plugincopy.py` | The pinned copy of the Claude Code plugin that a session loads |
| `prepare.py` | Installs a repository's packages before a session |
| `projects.py` | The project tool's projects and deliverables, as data |
| `sandbox.py` | Runs a command inside the macOS sandbox |
| `scan.py` | Checks what would become public before anything is pushed |
| `starter.py` | Starts a Claude session for each ready deliverable of a project |
| `wall.py` | The settings and environment of a session, and which `claude` runs |
