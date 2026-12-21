# v1 layout

The v1 code sits beside the prototype's: `lib/v1/`, `core/ontology-v1/`, `tests/v1/`. Nothing in the prototype imports it.
Each later deliverable adds its own files and edits no one else's.

| What | Where | Rule |
|---|---|---|
| Commands | `lib/v1/cmd/<name>.py` | One file per command: a `help` line and `run(args) -> int`. `my_cmd.py` is `factory my-cmd`. `factory --help` lists what is there. |
| Stages | `lib/v1/stages/<name>.py` | One file per stage: `handles = [<Status names>]` and `run(item)`. The loop calls it for items in those states. Two stages may not handle one state. |
| GitHub areas | `lib/v1/gh/<area>.py`, fake in `tests/v1/fakegh/<area>.py` | One module per area. Code reaches GitHub only through `gh.client()`. |
| Ontology | `core/ontology-v1/<topic>.yaml`, read by `lib/v1/ontology.py` | Names come from here. |
| Status | `lib/v1/status.py` | `set_status(item, to, why)` is the only code that writes Status. It checks the move against the ontology, writes Status, Since and `Code status`, and writes one event. An illegal move raises. |
| Events | `lib/v1/events.py` | `write(...)` appends one event per call to `$AGENT_FACTORY_HOME/events/v1.jsonl` in the ontology's event schema. |

Tests: `tests/run-all.sh --noclaude v1_skeleton` (and `v1_ontology`).
