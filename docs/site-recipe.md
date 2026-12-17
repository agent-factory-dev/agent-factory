# Site recipe

The one file a site brings (`recipe.md` in the site's folder). It adds to the factory's core; it can never loosen it. The core is `core/ontology.yaml`.

```mermaid
flowchart TB
  core["Core (core/ontology.yaml)<br/>words, stages, held reasons, levels, actions, floors"] --> run["What a run follows"]
  recipe["Site recipe (recipe.md)<br/>words, kinds of work, levels, budget, keeps_working"] -- "adds to" --> run
  recipe -. "can't loosen" .-x core
```

## Example

```markdown
---
site: test
version: 1
words:
  item: story
approvals:
  merge: amber
budget:
  items_per_day: 5
keeps_working:
  - git status --short
---

## Kinds of work
### Small text change
- For: an item asking to add, fix or remove a few lines of text.
- Checks: the asked-for text is there; nothing else in the repo changed.

## Extra rules
- Change only files the item names.
```

| Part | What it's for |
| --- | --- |
| `site`, `version` | Which site, and which version of the recipe. Every run record names the version and the recipe's sha256 |
| `words:` | Core word to this site's word (display and the builder prompt only), e.g. `item: story` |
| `approvals:` | Action to level. May raise the core level, never lower it |
| `budget:` | Optional. `items_per_day`, a whole number above 0; no `budget:` means no cap |
| `keeps_working:` | Commands that must still pass after every builder turn (run in a sandbox, 5-minute limit) |
| Kinds of work | Each type of item the site takes, with its `Checks`. An item may say `Kind: <name>`; otherwise the item check picks one. An unknown or unpicked kind holds the item `unclear`. The kind's Checks go to the builder and the checker word for word |
| Extra rules | Advisory prose; the core's rules come first and win |

`recipe-check <area>` checks the recipe and `site.yaml` against the core (prints `OK`, or one line per problem); `site-run` runs it first. Settings that are not words, levels or kinds (`send_backs`, `models`, `source`, `finish`) live in `site.yaml`, defaults in `config/defaults.yaml`.

## What the core fixes

These tables are checked against `core/ontology.yaml` by `tests/test_14_docs.sh`.

Core words (a recipe may rename these for display, nothing else):

| Word | Means |
| --- | --- |
| `site` | A walled place that runs the factory |
| `recipe` | The file a site brings |
| `kind` | One type of item, with its checks |
| `item` | One piece of work |
| `run` | One try at an item |
| `verdict` | The checker's PASS or SEND BACK |
| `record` | The written account of a run |
| `action` | Something a script does that has a level |

Levels, lowest to highest:

| Level | Means |
| --- | --- |
| `green` | Do it; it is in the record |
| `amber` | Do it, and tell the person in the record |
| `red` | Hold `needs-approval` until a person runs `site-approve` |

Core actions and the lowest level a recipe may give them:

| Action | Lowest level | What it is |
| --- | --- | --- |
| `merge` | `amber` | Merge a checked branch into the site's own main |
| `export` | `red` | Hand a checked branch to the site's source repo |

Floors (a site may be stricter, never below): checker model not haiku; `send_backs` from 1 to 4; finish step must be a folder under `finish/`.

## May and may never

| A site recipe may | A site recipe may never |
| --- | --- |
| Use its own words | Loosen or remove a core rule or floor |
| Add kinds of work | Change what a stage or held reason means |
| Raise a level, add checks and keeps-working commands | Skip the checker or the run record |
| Ask for a person's approval (raise `merge` to red) | Edit a version a run is using: make a new version |
