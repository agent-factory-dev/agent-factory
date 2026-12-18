# Cuts

Things removed because nothing used them. Git history keeps them: `git show <commit>^:<path>`. Each was checked with grep first; anything found in use stayed.

| Cut | Why | Commit |
| --- | --- | --- |
| `item-sources/` (README only) | No code read it; items come from `inbox/` | `b34fe52` |
| `item-checks/` (README only) | The item check is `bin/item-check` | `b34fe52` |
| `roles/` (README only) | The briefs are `agents/*.md` | `b34fe52` |
| Config key `held_after_minutes` | Only validated, never acted on | `b34fe52` |
| Config key `item_source` | Only validated, never acted on | `b34fe52` |
| Config keys `roles.requester`, `.builder`, `.checker`, `.finisher` | Only validated; no run asked a person to fill a role (a later change brought back `roles.requester`, `.builder`, `.checker` and `.merger`, now acted on: docs/site-recipe.md) | `b34fe52` |

A `factory.md` that still sets one of these keys is refused (`unknown setting`). No existing site did.

## Moved

| Moved | Why |
| --- | --- |
| `sites/` (with `_template/site.yaml`) to `docs/archive/sites-before-27b/` | Settings are now the `settings:` block of the area's `factory.md` (template: `templates/factory.md`). Kept for history |

## Known limits

| Limit | Detail |
| --- | --- |
| Old areas | An area with `.factory/recipe.md` or `.factory/site.yaml` (from an early version of areas) is refused. No tool moves it: `site-migrate` moves only the older sites from before areas |
| Later commits | After the first approval the factory does not pull the owner's later commits of a git area into the trusted main. Only a source is refreshed before each item |

## Kept because grep found them in use

| Kept | Used by |
| --- | --- |
| `finish/` (with `local-merge/`, `export/`) | `finish:` setting, `recipe-check` floor (`finish_folder`), the export step |
| `agents/`, `skills/`, `config/` READMEs | Each folder holds real files |
| `models.item_check` | `bin/item-check` reads it |
