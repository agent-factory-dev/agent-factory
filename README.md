# Agent Factory

Agent Factory is a fixed process that moves clear tickets from left to right and uses Claude for parts of the work. It runs on a Mac and works in the repositories of one GitHub organization.

Version 1 is not released yet. The tag `v1.0.0` belongs to an earlier prototype, whose files are in [archive/](archive/README.md). The code outside that folder is version 1 and the project tool that builds it; the project tool still uses a few parts the prototype left, which [docs/cuts.md](docs/cuts.md) and [core/README.md](core/README.md) name. `v1` in a name, as in `core/ontology-v1/`, means this version, the current one.

| Read | For |
|---|---|
| [docs/install.md](docs/install.md) | setting it up |
| [docs/pipeline.md](docs/pipeline.md) | the steps a ticket takes, and what each one hands to the next |
| [docs/README.md](docs/README.md) | how the code is laid out |

## Folders

| Folder | What is in it |
|---|---|
| `ideas/` | Turns a raw idea into a clear ticket |
| `delivery/` | Turns a clear ticket into merged code |
| `control/` | Runs everything and keeps it safe: the loop, pause, time limits, history, settings |
| `reports/` | Tells people what is going on |
| `setup/` | Makes a GitHub organization ready for the factory |
| `github/` | Everything that talks to GitHub |
| `bin/` | The commands. `factory` is the program; `factory-project` runs the projects that build this repository |
| `lib/` | Small helpers that the six folders above and the project tool share |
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
