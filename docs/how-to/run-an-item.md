# Run an item

```mermaid
flowchart LR
  a["1. Write an item file<br/>in inbox/"] --> b["2. site-run"] --> c["3. Watch the record"] --> d{"4. Result"}
  d -- done --> e["Merged locally,<br/>or branch factory/item"]
  d -- "held" --> f["Read why, fix, run again"]
```

## 1. Write an item

Copy `templates/item.md` into `~/.agent-factory/sites/<site>/inbox/<id>.md`. The id is the file name without `.md`. Say what you want and how you'd know it's right, in "Done when" lines. Optional line: `Kind: <name>` (a kind from the recipe).

```markdown
# Add a greeting to the README

## Done when
- [ ] The last line of README.md is `Hello from the factory`.
- [ ] Nothing else changed.
```

## 2. Start the run

```sh
site-run <site>              # takes the oldest file in inbox/
site-run <site> <item-file>  # or a named one
```

The file moves to `inbox/taken/` so it is not taken twice.

## 3. Watch it

```sh
ls ~/.agent-factory/sites/test/runs/
cat ~/.agent-factory/sites/test/runs/<id>-*.md
```

Or open the dashboard: `factory-dashboard`, then http://127.0.0.1:7419.

| Section of the record | Shows |
| --- | --- |
| Header | Item, site, recipe version and sha256, binary used |
| Stages | Each stage with start, end, minutes, tokens |
| Verdicts | Each checker verdict with reasons |
| Told the owner | Amber actions taken that you should know about |
| Held (only if stuck) | The reason and what a person must do |

## 4. What done looks like

| Site | You see |
| --- | --- |
| No `source:` | The item's branch merged into the site's own main; the record ends `done`. The site's repo has no working files: see the change with `git --git-dir ~/.agent-factory/sites/<site>/repo show main:README.md` |
| With `source:` | The item is held `needs-approval` first. Run `site-approve <site> <id>`, then `site-run <site> <id>`. Branch `factory/<id>` appears in your repo; you merge it |

## If it is held

| Reason | What to do |
| --- | --- |
| `unclear` | The item check had questions; answer them in the item and run again |
| `sent-back-limit` | The checker kept sending it back; read the verdicts, fix the item |
| `needs-approval` | `site-approve`, then `site-run <site> <id>` |
| `over-budget` | Wait for tomorrow, or raise `items_per_day` in a new recipe version |
| `stuck` | A git, bundle or merge problem; the record says which |

## If you do not want it any more

`site-drop <site> <id> [--reason "..."]` is a person's command. In order, each step checked before the next: it writes `<site>/drops/<id>.drop.json` (state `dropping`, with the folder `<site>/archive/dropped/<id>/<time>/`); saves `refs/factory/<id>` there as a verified git bundle; moves the item file, run records, work clone and approval marker in; deletes the ref (only if it still has the bundled sha); and sets state `dropped` with a `dropped` event. Nothing is deleted. It refuses while the item's run holds its lock. If a drop was cut short, run `site-drop` again: it repeats from the first unfinished step in the folder the sidecar names. A dropped item runs again only if a person puts its item file in `inbox/` (any way: a new file, `mv`, `cp -p`): site-run then writes a `queued` event with reason `readded`. An item whose drop is unfinished is refused with the command to finish it, and skipped so it never blocks the queue.

Exit codes of `site-run`: 0 done, 1 held, 2 refused (bad recipe or wall), 3 not logged in, 4 an answer could not be read (item back in inbox/).
