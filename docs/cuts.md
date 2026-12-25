# Cuts

Things removed because nothing used them. Git history keeps them: `git show <commit>^:<path>`. Each was checked with grep first; anything found in use stayed.

| Cut | Why | Commit |
| --- | --- | --- |
| `item-sources/` (README only) | No code read it; items come from `inbox/` | `b34fe52` |
| `item-checks/` (README only) | The item check was `bin/item-check`, now archived too | `b34fe52` |
| `roles/` (README only) | The briefs were `agents/*.md`, now archived too | `b34fe52` |
| Config key `held_after_minutes` | Only validated, never acted on | `b34fe52` |
| Config key `item_source` | Only validated, never acted on | `b34fe52` |
| Config keys `roles.requester`, `.builder`, `.checker`, `.finisher` | Only validated; no run asked a person to fill a role (a later change brought back `roles.requester`, `.builder`, `.checker` and `.merger`, now acted on: archive/docs/site-recipe.md) | `b34fe52` |

A `factory.md` that still sets one of these keys is refused (`unknown setting`). No existing site did.

## The prototype, moved to `archive/`

The present program does not use these. Each keeps its path under `archive/`, so `lib/board.py` is now `archive/lib/board.py`, and `git log --follow` shows its history. The prototype as it was released is commit `33bdbea`, tag `archive/prototype`.

| Part | New place |
| --- | --- |
| Running items in an area: `site-run`, `site-new`, `item-check` | `archive/bin/`; their code in `archive/lib/`: `sitefile.py`, `source.py`, `records.py`, `journal.py`, `runqueue.py`, `keeps.py` |
| The markdown inbox: `site-add` | `archive/bin/site-add` |
| A person's steps: `site-approve`, `site-verdict`, `site-drop` | `archive/bin/` |
| Finish steps: local merge, export, push and pull request | `archive/finish/` (`local-merge/`, `export/`, `push-pr/`), `archive/lib/pushpr.py`, `archive/lib/redpaths.py` |
| Person roles | `archive/lib/roles.py` |
| An area's own stages | `archive/lib/stages.py` |
| Kinds of work and the site file's reader: `recipe-check` | `archive/lib/kinds.py`, `archive/lib/recipe.py`, `archive/bin/recipe-check` |
| Proposals: `site-proposals` | `archive/lib/proposals.py`, `archive/bin/site-proposals` |
| The move from sites to areas: `site-migrate` | `archive/bin/site-migrate` |
| The check of an area's sandbox: `site-check-wall` | `archive/bin/site-check-wall` |
| Setting up an area: `factory-setup`, `factory-notify`, `factory-config` | `archive/bin/` |
| Settings every area started with | `archive/config/` |
| The board message and the list of waiting items | `archive/lib/board.py`, `archive/lib/review_queue.py` |
| The Discord bot as a program of its own: `factory-bot run`, `add`, `import` | `archive/bot/`, with the last full versions of `core.py`, `cli.py` and `README.md`; `archive/bin/factory-bot` |
| The builder's and checker's briefs | `archive/agents/` |
| The skill `work-item` | `archive/skills/work-item/` |
| The blank site file and item | `archive/templates/factory.md`, `archive/templates/item.md` |
| The README | `archive/prototype-README.md` |
| Its pages: this list as it was, how it works, structure, glossary, site recipe, item home, events, how-to, explainer, proof runs, wall check results, and the older archive | `archive/docs/` |
| Its tests, their helpers and fixtures | `archive/tests/`. The checks that load a module of `lib/` directly, without a run of `site-run`, are live in `tests/test_lib_*.sh` |

Files that stay lost the parts that needed the ones above. The last full versions are in commit `c1e85ac2` (`git show c1e85ac2:<path>`):

| File | What went |
| --- | --- |
| `bin/factory-login` | The sandbox check after the login |
| `bin/factory-install` | `--area`, which gave an area its copy of the plugin |
| `bin/factory-dashboard` | An area's scores, own words, own stages and unsent alerts |
| `lib/notify.py` | The refresh of the board message |
| `lib/wall.py` | Reading an area's `source` file; an area that has one is refused |

`lib/area.py`, `items.py`, `notify.py`, `plugincopy.py`, `prepare.py` and `wall.py` still hold functions that only the prototype called: the present program uses other parts of the same files.

## Moved

| Moved | Why |
| --- | --- |
| `sites/` (with `_template/site.yaml`) to `archive/docs/archive/sites-before-27b/` | Settings are now the `settings:` block of the area's `factory.md` (template: `archive/templates/factory.md`). Kept for history |
