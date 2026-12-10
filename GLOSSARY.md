# Glossary

One word for each thing. Older names in brackets are retired.

## The parts

| Term | Meaning |
| --- | --- |
| Factory | This plugin. It runs work for any job and knows nothing about any of them |
| Job | One separate work area, e.g. Job A, Job B. It has its own board, repos, rules and credentials. (Was: domain, block, area, org) |
| Adapter | The file set that adds a job to the factory: its extension, board, repos and credentials. It lives in the job's own GitHub |
| Wall | What keeps jobs apart. Each job has its own config folder, memory and credentials, so one job can't see another |
| Governance | The walls plus the gate |

## The ontology

| Term | Meaning |
| --- | --- |
| Core | The words and states every job shares. Part of the factory, rarely changed |
| Extension | A job's own words, item types, states and rules, mapped onto the core. It can rename and add, never redefine |
| Item | One unit of work on a board. (Was: card, task, story) |
| States | `ready` → `in progress` → `review` → `done`, plus `blocked` |
| Action | The only ways an item changes state: start, block, submit, merge, done with proof |
| Gate | Checks every action against the core and the job's rules before it happens. A refusal is a rule, not an agent's judgement |

## Running

| Term | Meaning |
| --- | --- |
| Board | The job's list of items on GitHub. Where you give it work |
| Orchestrator | One per job. Picks up Ready items and starts runs. You can attach to it |
| Run | One agent doing one item, then stopping |
| Proof | What a run leaves on the item: what was asked, how it was met, the evidence |
| Needs you | The short list of things only you can decide. Usually empty |
