# Run an item

```mermaid
flowchart LR
  a["1. Write an item file<br/>in inbox/"] --> b["2. site-run"] --> c["3. Watch the record"] --> d{"4. Result"}
  d -- done --> e["Merged locally,<br/>or branch factory/item"]
  d -- "held" --> f["Read why, fix, run again"]
```

## 1. Write an item

Copy `templates/item.md`, fill it in, and put it in the inbox with `site-add <area> <file>.md` (it copies the file into `<area>/.factory/inbox/`; it refuses a name already there, a link or a folder, and never overwrites). The id is the file name without `.md`. Say what you want and how you'd know it's right, in "Done when" lines. Optional line: `Kind: <name>` (a kind from the recipe).

```markdown
# Add a greeting to the README

## Done when
- [ ] The last line of README.md is `Hello from the factory`.
- [ ] Nothing else changed.
```

## 2. Start the run

```sh
site-run <area>              # resumes an unfinished item, else takes the oldest file in inbox/
site-run <area> <item-file>  # or a named one
site-run <area> --all        # the whole queue, one item at a time, then exits 0 (nothing runnable left)
```

`--all` runs one item after another (each a plain `site-run <area>`), and each pass first sends again any alert left
unsent and lets a session hold run again when it is due. It stops at a usage limit (exit 5), a missing login (exit 3)
or anything but done or held. A second `--all` in the same area is refused (exit 6) while one runs, also after the
first was killed, until its last run ends. When today's `items_per_day` is used up, unfinished items still resume,
but no inbox file is taken: the inbox waits (exit 7, no hold, no alert); run `site-run <area> --all` tomorrow.
If `factory.md` on the trusted main changed since it was approved, the next run holds one item `site-file-changed`
(with an alert); `--all` then takes nothing more (exit 1) until the change is approved (`site-approve <area> --site-file`).
`--all` never releases that item: after the approval, run it by name (`site-run <area> <item>`).

The file moves to its item home `items/<id>/item.md` (the id is the file name; if that is in use, `<name>-2`, and an event says so). Everything about the item stays there: `journal.json` (where it is; written before each stage), `runs/` (records), `approved`. If a run is killed, the next `site-run <area>` redoes the unfinished stage; a merge or export already made is not made twice. A stage over its time limit (`stage_minutes.<stage>` in factory.md, else the core's) is stopped and held `stuck`. See docs/item-home.md.

## 3. Watch it

```sh
ls ~/.agent-factory/sites/test/items/<id>/runs/
cat ~/.agent-factory/sites/test/items/<id>/runs/<id>-*.md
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
| No `source:` | The item's branch merged into the site's own main; the record ends `done`. The site's repo has no working files: see the change with `git --git-dir <area>/.factory/repo show main:README.md` |
| With `source:` | The item is held `needs-approval` first. Run `site-approve <area> <id>`, then `site-run <area> <id>`. Branch `factory/<id>` appears in your repo; you merge it |

## If it is held

| Reason | What to do |
| --- | --- |
| `unclear` | The item check had questions; answer them in the item and run again |
| `sent-back-limit` | The checker kept sending it back; read the verdicts, fix the item |
| `needs-approval` | `site-approve`, then `site-run <area> <id>` |
| `needs-review` | You are the checker (`roles.checker: person`). Read the diff in `.factory/items/<id>/review/`, then `site-verdict <area> <id> pass` or `site-verdict <area> <id> send-back "<why>"`, then `site-run <area> <id>` |
| `needs-person` | You are the builder (`roles.builder: person`). Commit on branch `item-<id>` in `.factory/person/<id>` (your own clone; no agent session can reach it), close any shell or editor in that folder, then `site-run <area> <id>` |
| `needs-stage` | One of the area's person stages: read the change, then `site-approve <area> <id> --stage`, then `site-run <area> <id>` |
| `over-budget` | A file named on the command line when today's budget was used up. Wait for tomorrow, or raise `items_per_day` in a new recipe version |
| `stuck` | A git, bundle or merge problem, a stage over its time limit, or a stage killed 3 times; the record says which |

## If you do not want it any more

`site-drop <area> <id> [--reason "..."]` is a person's command. In order, each step checked before the next: it writes `items/<id>/drop.json` (state `dropping`, naming the folder `archive/dropped/<id>/<time>/`); saves `refs/factory/<id>` in the item home as a verified git bundle; moves a leftover work clone in; deletes the ref (only if it still has the bundled sha); renames the whole `items/<id>/` to the archive folder; and sets state `dropped` with a `dropped` event. Nothing is deleted, and inbox/ is never touched. It refuses while the item's run holds its lock. If a drop was cut short, run `site-drop` again: it repeats from the first unfinished step. To run a dropped item again, put a file in `inbox/`: it becomes a new item (`<id>-2`). An item whose drop is unfinished is refused by name and skipped by the queue, so it never blocks it.

Exit codes of `site-run`: 0 done, 1 held, 2 refused (bad recipe or wall), 3 held `needs-login`, 4 an answer could not be read (the item waits in its home and the next run redoes the stage), 5 held `usage-limit` (or the area is waiting out one), 6 another `--all` is running in this area, 7 over `items_per_day` for today (nothing taken: the inbox waits; run `--all` tomorrow).
