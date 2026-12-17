# Site recipe

The one file a site brings. It adds to the factory's core; it can never loosen it.

```mermaid
flowchart TB
  core["Core (in the plugin)<br/>steps, states, rules for every site"] --> run["What a run follows"]
  recipe["Site recipe (in the site)<br/>words, kinds of work, extra rules"] -- "adds to" --> run
  recipe -. "can't loosen" .-x core
```

## Example: the test site's recipe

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
- For: an issue asking to add, fix or remove a few lines of text.
- Checks: the asked-for text is there; nothing else in the repo changed.

## Extra rules
- Change only files the issue names.
```

| Part | What it's for |
| --- | --- |
| `site`, `version` | Which site, and which version of the recipe. Every run record names the version it used |
| `words:` | Core word to this site's word (display and the builder prompt only), e.g. `item: story`. Only core words: site, recipe, kind, item, run, verdict, record, action |
| `approvals:` | Action to level (green, amber, red). May raise the core level (`merge` amber, `export` red), never lower it |
| `budget:` | `items_per_day`, a whole number above 0 |
| `keeps_working:` | Commands that must still pass (listed; run by a later item) |
| Kinds of work | Each type of item this site takes, with the checks the checker uses. An item may name its kind (`Kind: <name>`); otherwise the item check picks one. An unknown or unpicked kind holds the item `unclear`. The kind and its Checks go to the builder and the checker word for word |
| Extra rules | Advisory prose; the core's rules come first and win |

`bin/recipe-check <site>` checks the recipe and `site.yaml` against `core/ontology.yaml` (prints OK, or one line per problem) and `site-run` runs it first. Every run record carries the recipe's sha256.

## May and may never

| A site recipe may | A site recipe may never |
| --- | --- |
| Use its own words | Loosen or remove a rule for every site |
| Add kinds of work | Change what a state means |
| Add stricter rules and extra checks | Skip the checker or the run record |
| Ask for a person's approval before merge | Edit a version a run is using: make a new version |
