# Run an item

```mermaid
flowchart LR
  a["1. Open an issue<br/>on the site's repo"] --> b["2. site-run"] --> c["3. Watch the run record"] --> d{"4. Result"}
  d -- Complete --> e["Pull request merged,<br/>issue closed"]
  d -- Held --> f["Read why in the run record,<br/>fix, run again"]
```

## 1. Open an issue

Write what you want done and how you'd know it's right. Example:

> **Title:** Add a greeting to the README
> **Body:** Add the line `Hello from the factory` at the end of README.md. Done when that line is there and nothing else changed.

## 2. Start the run

```sh
site-run <site name> <issue number>
# example
site-run test 1
```

## 3. Watch it

The run record is written as the run goes:

```sh
cat ~/.agent-factory/sites/test/runs/1-*.md
```

| Section of the run record | Shows |
| --- | --- |
| Header | Item, site, recipe version, start time |
| States | Each state with its time: Idle → Running (Plan, Build, Check) → Merge → Complete |
| Checks | The checks the builder wrote in Plan |
| Verdicts | Each checker verdict, PASS or SEND BACK, with reasons |
| Links | The issue, the pull request, the merge |
| Held (only if stuck) | Why, and what a person needs to do |

## 4. What done looks like

| Where | You see |
| --- | --- |
| The issue | Closed by the pull request |
| The pull request | Merged, with the checker's verdict in a comment |
| The run record | Ends in `Complete` |

If it ends in **Held**, the last section says why. Fix that, then run `site-run test 1` again; it starts a new run record.
