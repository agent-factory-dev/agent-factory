# Agent Factory

A Claude Code plugin that takes work from a board, builds it, proves it and merges it, with no person in the loop.

| Part | What it is |
| --- | --- |
| Plugin (this repo) | The engine. The same on every machine. It knows nothing about any work area |
| Adapter | One for each work area. Each says which board and repos to use, the area's own words and rules, and its credentials. It lives in that area's own GitHub. Adapters never talk to each other |

Status: shell only. The design is being worked out.
