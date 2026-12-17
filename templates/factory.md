---
site: {{site}}
version: 1
words:
  item: item
approvals:
  merge: amber
budget:
  items_per_day: 5
keeps_working:
  - git status --short
# Settings (anything left out comes from the plugin's config/defaults.yaml and core/ontology.yaml).
settings:
  send_backs: 2
  finish: local-merge
---

## Words
<!-- The front matter's "words:" gives this site's own names, e.g. "item: story". Only core words
(site, recipe, kind, item, run, verdict, record, action) can be renamed. Display only: events and
records always use the core words. -->

## Kinds of work
<!-- Each type of item this site takes, with the checks the checker uses. Every kind needs Checks. -->
### Task
- For: any piece of work this site takes.
- Checks: every "Done when" line of the item is met and shown by a command or a file.

## Extra rules
<!-- Rules stricter than the core's. Advisory prose: the core's rules come first and win. -->
