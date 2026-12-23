# Agent Factory

Agent Factory is a fixed process that moves clear tickets from left to right and uses Claude for parts of the work. It runs on a Mac and works in the repositories of one GitHub organization.

Version 1 is not released yet. The tag `v1.0.0` belongs to an earlier prototype, whose files are in [archive/](archive/README.md). The code outside that folder is version 1 and the project tool that builds it; the project tool still uses a few parts the prototype left, which [docs/cuts.md](docs/cuts.md) and [core/README.md](core/README.md) name. `v1` in the name of a folder or a test means this version, the current one.

| Read | For |
|---|---|
| [docs/v1/install.md](docs/v1/install.md) | setting it up |
| [docs/v1/pipeline.md](docs/v1/pipeline.md) | the steps a ticket takes, and what each one hands to the next |
| [docs/v1/README.md](docs/v1/README.md) | how the code is laid out |

## Folders

| Folder | What is in it |
|---|---|
| `bin/` | The commands. `factory` is the program; `factory-project` runs the projects that build this repository |
| `lib/` | The program's code: `lib/v1/`, and the helpers it shares with the project tool |
| `core/` | The names and rules the program works by: states, allowed moves, ticket types. [core/README.md](core/README.md) says which file is whose |
| `agents/` | The instructions each Claude session gets |
| `skills/` | Two skills for the owner's own Claude sessions: hand over ideas, rethink a ticket |
| `templates/` | Files the installer fills in |
| `bot/` | The connection to Discord, for messages and buttons |
| `docs/` | The documentation |
| `tests/` | The tests. `tests/run-all.sh` runs them; [docs/ci.md](docs/ci.md) says what runs where |
| `tools/` | Scripts the automatic tests on GitHub use |
| `archive/` | The prototype. Nothing in it is used |

MIT license: [LICENSE](LICENSE).
