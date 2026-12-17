# How the plugin is laid out

Each part has one folder or one script. To swap a part, replace it or change one config line.

```mermaid
flowchart LR
  I[inbox/<br>item files] --> C[bin/item-check<br>is the item clear?]
  C --> B[agents/builder.md<br>does the work]
  B --> K[agents/checker.md<br>judges the work]
  K -- sent back, up to send_backs times --> B
  K -- passes --> F[finish/<br>local-merge or export]
  CFG[(config/defaults.yaml<br>+ site.yaml + recipe.md)] -.-> C
  CFG -.-> B
  CFG -.-> K
  CFG -.-> F
  I & C & B & K & F --> E[bin/factory-event<br>events log]
  E --> D[bin/factory-dashboard<br>web page]
```

Solid arrows are the item's path; dotted arrows are settings being read. An **event** is one line in the log saying what happened.

| Part | What it does | Swap |
| --- | --- | --- |
| `bin/` | The commands (see the [README](../README.md)) | Replace one script |
| `core/` | `ontology.yaml` (the words, stages, levels, floors) and its reader | Change the core, for every site |
| `lib/` | One reader per file kind (recipe, records, kinds, source, wall, sandbox) | Replace one reader |
| `agents/`, `skills/` | The builder and checker briefs; the steps every builder follows | Edit one brief |
| `finish/` | What "done" does: `local-merge` or `export` (each has a README) | Change `finish` in `site.yaml` |
| `config/defaults.yaml` | Settings every site starts with | A site's `site.yaml` wins |
| `templates/` | The blank recipe and item `site-new` and people copy | Edit the template |
| `sites/_template/` | A commented example `site.yaml` | Copy it |
| `tests/` | One test script per item; `tests/test_14_docs.sh` checks these docs | Add a test |

## Settings

| Setting | Where | Default | Allowed |
| --- | --- | --- | --- |
| `send_backs` | `site.yaml` | 2 | 1 to 4 |
| `models.builder`, `models.checker`, `models.item_check` | `site.yaml` | sonnet, opus, sonnet | any model name; the checker is never haiku |
| `finish` | `site.yaml` | `local-merge` | a folder under `finish/` |
| `source` | `site.yaml` | none | an absolute local folder path; needs `finish: export` |
| `words`, `approvals`, `budget`, `keeps_working` | `recipe.md` front matter | see [site recipe](site-recipe.md) | |

`factory-config <site> <key>` prints the value in force. A value out of range, or a setting nobody reads, is refused with a message.

## A site's home

```
~/.agent-factory/sites/<site>/
├── recipe.md     the site recipe
├── site.yaml     this site's settings
├── inbox/        new items from people (only); a taken one moves to items/<id>/
├── repo/         the trusted repo (bare)
├── work/         throwaway clones, one per run
├── items/<id>/   one item: item.md, journal.json (its state, written by the factory), runs/ (records: .md for people,
│                 .json the factory trusts), approved (docs/item-home.md)
├── locks/        one lock file per item: site-run and site-drop never touch an item at the same time
├── archive/      dropped items (`dropped/<item>/<time>/`, with drop.json), the old layout (`layout-<time>/`); never deleted
├── config/       the site's own Claude config folder (login, settings)
└── shell/, gh/, gitconfig   the site's own shell, gh and git settings
```

Events go to `~/.agent-factory/events/<site>.jsonl`; the installed plugin copy to `~/.agent-factory/plugin/current`.

## Roles

| Role | Done by | Notes |
| --- | --- | --- |
| Builder | an agent (`agents/builder.md`) | In a throwaway clone; never merges or judges |
| Checker | a fresh agent (`agents/checker.md`) | Sees the item, the diff and the kind's Checks |
| Finisher | the `site-run` script | Merges or exports; never an agent |
| Approver | a person | `site-approve`; no agent can |
| Dropper | a person | `site-drop`; no agent can |
