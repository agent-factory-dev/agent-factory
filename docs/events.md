# Event format

Each thing that happens to an item is one line of JSON, added to the end of
`$AGENT_FACTORY_HOME/events/<site>.jsonl`. `AGENT_FACTORY_HOME` defaults to `~/.agent-factory`.
Lines are only ever added, never changed.

| Field | Needed | What it is |
| --- | --- | --- |
| `time` | yes | When it happened, ISO 8601 in UTC, e.g. `2026-12-12T10:15:00Z` |
| `site` | yes | Which factory site wrote it, e.g. `pseudo` (same as the file name) |
| `item` | yes | The item's id, e.g. `01` |
| `title` | first event | The item's name in a few words; later events may leave it out (`factory-event` takes `title=...`) |
| `stage` | yes | One of the seven stages below |
| `actor` | yes | Who did it: `builder`, `checker`, `person`, ... |
| `doing` | yes | One plain line: what is happening now |
| `minutes` | no | Minutes spent in this step (number) |
| `tokens` | no | Tokens used in this step (whole number) |
| `reason` | no | Why, mostly for `sent-back` and `held` |

## Stages

| Stage | Meaning | Where it shows |
| --- | --- | --- |
| `queued` | Waiting to start | Lane 1 |
| `checking-item` | The item itself is being checked | Lane 2 |
| `building` | Being built | Lane 3 |
| `checking-work` | The finished work is being checked | Lane 4 |
| `done` | Finished | Lane 5 |
| `held` | Stopped, waiting for a person | Side branch |
| `sent-back` | Check failed, going back to build | Side branch |

An item sits in the stage of its newest event.

## Writing one

    bin/factory-event pseudo 01 building "writing the dashboard" actor=builder minutes=12 tokens=40000

A stage name that is not in the table is refused.
