# Cuts

Things removed because nothing used them. Git history keeps them: `git show <commit>^:<path>`. Each was checked with grep first; anything found in use stayed.

| Cut | Why | Commit |
| --- | --- | --- |
| `item-sources/` (README only) | No code read it; items come from `inbox/` | `b34fe52` |
| `item-checks/` (README only) | The item check is `bin/item-check` | `b34fe52` |
| `roles/` (README only) | The briefs are `agents/*.md` | `b34fe52` |
| Config key `held_after_minutes` | Only validated, never acted on | `b34fe52` |
| Config key `item_source` | Only validated, never acted on | `b34fe52` |
| Config keys `roles.requester`, `.builder`, `.checker`, `.finisher` | Only validated; no run asked a person to fill a role | `b34fe52` |

A site's `site.yaml` that still sets one of these keys is now refused (`unknown setting`). No existing site did.

## Kept because grep found them in use

| Kept | Used by |
| --- | --- |
| `finish/` (with `local-merge/`, `export/`) | `finish:` setting, `recipe-check` floor (`finish_folder`), the export step |
| `sites/_template/site.yaml` | Referenced by `site-new` and the config docs |
| `agents/`, `skills/`, `config/`, `sites/` READMEs | Each folder holds real files |
| `models.item_check` | `bin/item-check` reads it |
