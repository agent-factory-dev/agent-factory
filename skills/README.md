# skills/

| Skill | Who uses it | What it does |
|---|---|---|
| `braindump` | The owner: `/agent-factory:braindump [file]` | Free talk or a text file -> a table of Ideas -> the kept ones, with the raw text, in one drop file |
| `rethink` | The owner: `/agent-factory:rethink factory-site#<number>` | Questions about an item in Rethink -> a verdict (shape or drop) in one drop file |

The owner starts a session that has them with `claude --plugin-dir ~/.agent-factory/plugin/current`. The drop files are applied by the loop: `docs/pipeline.md`.
