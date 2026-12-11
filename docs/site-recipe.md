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
---

## Words
- An item is called an item.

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
| Words | This site's own names, e.g. call an item a "story" |
| Kinds of work | Each type of item this site takes, with the checks the checker uses |
| Extra rules | Rules stricter than the core's |

## May and may never

| A site recipe may | A site recipe may never |
| --- | --- |
| Use its own words | Loosen or remove a rule for every site |
| Add kinds of work | Change what a state means |
| Add stricter rules and extra checks | Skip the checker or the run record |
| Ask for a person's approval before merge | Edit a version a run is using: make a new version |
