# How the plugin is laid out

Each part has one folder (or one script). To swap a part, replace its folder or change one line in the config.

```mermaid
flowchart LR
  S[item-sources/<br>where items come from] --> C[item-checks/<br>is the item clear?]
  C --> B[roles/ builder<br>does the work]
  B --> K[roles/ checker<br>judges the work]
  K -- sent back, up to send_backs times --> B
  K -- passes --> F[finish/<br>what done does]
  CFG[(config/defaults.yaml<br>+ site.yaml)] -.-> C
  CFG -.-> B
  CFG -.-> K
  CFG -.-> F
  S & C & B & K & F --> E[bin/factory-event<br>events log]
  E --> D[bin/factory-dashboard<br>web page]
```

Terms: a **site** is one project the factory works on. An **item** is one piece of work. A **role** is a job an agent does. An **event** is one line in the log saying what happened. Solid arrows are the item's path; dotted arrows are settings being read.

| Part | What it does | Inputs and outputs | Swap without touching other parts |
| --- | --- | --- | --- |
| Item source (`item-sources/`) | Finds new items | In: the place items live (default: an inbox folder). Out: item text and an id | Change `item_source`, or add a folder |
| Item check (`item-checks/`) | Says if an item is clear enough to build | In: item text. Out: pass, or a list of questions | Replace the folder's instructions |
| Roles (`roles/`, `agents/`) | Builder does the work, checker judges it, finisher closes it | In: item, work area. Out: finished work, or a verdict | Edit one role's brief |
| Model per role (`config/`) | Picks the AI model for each role | In: `models.builder`, `models.checker`, `models.item_check`. Out: a model name | Change one config line |
| Finish step (`finish/`) | Decides what "done" does (default: merge on this Mac) | In: checked work. Out: work in its final place | Change `finish`, or add a folder |
| Events (`bin/factory-event`, `docs/events.md`) | Records each step as one log line | In: site, item, stage, text. Out: a line in `events/<site>.jsonl` | Anything that writes the same line format |
| Dashboard (`bin/factory-dashboard`) | Shows the log as a web page | In: the log. Out: a page on 127.0.0.1:7419 (read-only) | Replace the script; it only reads the log |
| Sites (`sites/`, `bin/factory-config`) | Holds each project's settings | In: `site.yaml` (overrides). Out: the value in force | Edit one site's `site.yaml` |

Config rule: a site's `site.yaml` wins; anything it leaves out comes from `config/defaults.yaml`. A value outside its allowed range (for example `send_backs: 5`) is refused with a message.
