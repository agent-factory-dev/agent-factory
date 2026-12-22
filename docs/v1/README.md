# v1 layout

The v1 code sits beside the prototype's: `lib/v1/`, `core/ontology-v1/`, `tests/v1/`. Nothing in the prototype imports it.
Each later deliverable adds its own files and edits no one else's.

| What | Where | Rule |
|---|---|---|
| Commands | `lib/v1/cmd/<name>.py` | One file per command: a `help` line and `run(args) -> int`. `my_cmd.py` is `factory my-cmd`. `factory --help` lists what is there. |
| Stages | `lib/v1/stages/<name>.py` | One file per stage: `handles = [<Status names>]` and `run(ctx, item)`, and hooks for work that belongs to no state (`on_tick`, `on_start`, `on_event`). Two stages may not handle one state. How they connect: [pipeline.md](pipeline.md). |
| Contracts | `lib/v1/contracts.py`, `lib/v1/runner.py`, stubs in `tests/v1/stubs.py` | What a stage is called with, the data it leaves for the next, and how it runs a Claude session. |
| GitHub areas | `lib/v1/gh/<area>.py`, fake in `tests/v1/fakegh/<area>.py` | One module per area. Code reaches GitHub only through `gh.client()`. |
| Ontology | `core/ontology-v1/<topic>.yaml`, read by `lib/v1/ontology.py` | Names come from here. |
| Status | `lib/v1/status.py` | `set_status(item, to, why)` is the only code that writes Status. It checks the move against the ontology, writes Status, Since and `Code status`, and writes one event. An illegal move raises. |
| Triage | rules in `lib/v1/triage.py`, stage in `lib/v1/stages/triage.py`, prompt in `agents/v1/triager.md` | The model judges and scores; code computes Value and routes. `factory triage --dry-run --from-file ideas.jsonl` shows where the ideas of a file would go and writes nothing; use it to tune the `triage` group of the site config. |
| Owner's skills | `skills/braindump/`, `skills/rethink/`; `factory idea search`, `factory idea show`, `factory drop` | The session sees what the commands print and hands over one drop file. It never holds a token and never writes to GitHub. |
| Events | `lib/v1/events.py` | `write(...)` appends one event per call to `$AGENT_FACTORY_HOME/events/v1.jsonl` in the ontology's event schema. |
| Telemetry | `lib/v1/telemetry.py` | Metrics from the events, for the dashboard, `factory summary --week` and the weekly results page. See [telemetry.md](telemetry.md). |

Tests: `tests/run-all.sh --noclaude v1_skeleton` (also `v1_ontology`, `v1_contracts`).
