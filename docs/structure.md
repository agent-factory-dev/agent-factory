# How the plugin is laid out

Each part has one folder or one script. To swap a part, replace it or change one config line.

```mermaid
flowchart LR
  I[inbox/<br>item files] --> C[bin/item-check<br>is the item clear?]
  C --> B[agents/builder.md<br>does the work]
  B --> K[agents/checker.md<br>judges the work]
  K -- sent back, up to send_backs times --> B
  K -- passes --> F[finish/<br>local-merge or export]
  CFG[(config/defaults.yaml<br>+ the area's factory.md)] -.-> C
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
| `finish/` | What "done" does: `local-merge`, `export` or `push-pr` (each has a README) | Change `finish` in `factory.md`'s `settings:` |
| `config/defaults.yaml` | Settings every site starts with | The area's `factory.md` settings win |
| `templates/` | The blank `factory.md` and item `site-new` and people copy | Edit the template |
| `tests/` | One test script per item; `tests/test_14_docs.sh` checks these docs | Add a test |

## Settings

| Setting | Where | Default | Allowed |
| --- | --- | --- | --- |
| `send_backs` | `factory.md` settings | 2 | 1 to 4 |
| `models.builder`, `models.checker`, `models.item_check` | `factory.md` settings | sonnet, opus, sonnet | any model name; the checker names sonnet or higher, never haiku |
| `finish` | `factory.md` settings | `local-merge` | a folder under `finish/`: `local-merge`, `export`, `push-pr` |
| `branch` | `factory.md` settings | `factory/{id}-{slug}` | push-pr's branch name: `{id}`, `{slug}`, `{issue}`; holds `{id}` or `{issue}` |
| `scan_deny` | `factory.md` front matter | none | words the push-pr scan holds on |
| source | `.factory/source` | none | an absolute local folder path (set once by `site-new --source`); needs `finish: export` |
| `words`, `approvals`, `keeps_working` | `factory.md` front matter | see [site recipe](site-recipe.md) | |
| Conventions, deny paths | `factory.md` sections `## Conventions`, `## Deny paths` | none (deny paths: the core floor always) | see [site recipe](site-recipe.md) |
| Area stages, every-kind Checks | `factory.md` `## Stages`, `### Every kind` | none (the core stages always run, in order) | see [site recipe](site-recipe.md) |

`factory-config [<area>] <key>` prints the value in force (from the approved, committed `factory.md`). A value out of range, or a setting nobody reads, is refused with a message.

The floors (checker model at least sonnet and never haiku, `send_backs` 1 to 4, red for `export`, `site-file-change`
and `plugin-change`) live in the plugin's `core/ontology.yaml`, so in each area's pinned copy too: the stricter of the
running code's and the copy's applies. The site file can never lower one, name a plugin version, or set a wall key
(`wall`, `sandbox`, `permissions`, `plugin`, `floors` ...): the wall is built by code only. Unknown keys are refused.

## An area's state

An **area** is a folder of yours (usually a git repo). `site-new <area>` makes its state folder `<area>/.factory/`
and adds `/.factory/` to `<area>/.git/info/exclude` (never `.gitignore`: nothing is committed). Nothing lists areas:
each command takes the area's path, or finds the area from the folder it runs in (lib/area.py).

```
<area>/.factory/
├── id, path      a random id; the area's real path when it was made (a moved or copied area: runs refuse until
│                 site-new --rebind <area>, which archives the old path and settings in archive/rebind-<time>/)
├── source        the source repo's path (only if made with --source)
├── (approved site file)  the approved factory.md: sha256, git blob, time
├── inbox/        new items from people (only); a taken one moves to items/<id>/
├── repo/         the trusted repo (bare): a clone of the area's main, or seeded from a plain folder's files
├── work/         throwaway clones, one per run
├── items/<id>/   one item: item.md, journal.json (its state, written by the factory), runs/ (records: .md for people,
│                 .json the factory trusts), approved (docs/item-home.md)
├── locks/        one lock file per item: site-run and site-drop never touch an item at the same time
├── proposals/    friction proposals: <time>-<item>.json (the state) and .md (quoted, for people); site-proposals
├── archive/      dropped items (`dropped/<item>/<time>/`, with drop.json), the old layout (`layout-<time>/`), closed
│                 proposals (`proposals/`); never deleted
├── config/       the site's own Claude config folder (login, settings)
├── plugin/, plugin.lock   the area's pinned plugin copy (what its sessions load) and its lock: version, commit, tree
│                 hash (factory-install --area; an update needs the owner's typed tree hash; old copies go to archive/)
├── notify.json, notify.log   the area's own alert hook (no fallback anywhere); with none, alerts go to notify.log
└── shell/ (shell/tmp), gh/, gitconfig   the site's own shell (read-only .zshrc, .zshenv, also in the settings' denyWrite; sessions write only shell/tmp), gh and git settings
```

`site-run` refuses (exit 2, one line with the next command) a moved or copied area, `.factory/` not excluded from
git, any `.factory/` path tracked on the trusted repo's main, a `.factory` (or a folder or file the factory uses in
it) that is a symbolic link, and an area the wall would not cover (not under a denied root, or inside a folder
re-opened to every area). From inside a folder, the nearest folder with `.factory` or `.git` decides: a git repo
that is not an area is refused. For a plain folder, secret-looking files (`.env`, `.env.*`, `*.pem`, `*.key`,
`id_rsa*`, `id_ed25519*`, `.npmrc`, `.netrc`, `.pypirc`, `credentials*`, `*.p12`, `*.keystore`) are not copied
into `repo/`; their names are printed once. For now, events still go to
`~/.agent-factory/events/<area id>.jsonl` (the area's random id; its folder name is shown, never a key). The
machine-wide install `~/.agent-factory/plugin/current` (with `<version>-<sha>.lock`) is only the source that
`factory-install --area` copies from: no session loads or reads it. `site-run` refuses (exit 2) while the area's
`plugin/` is missing, has no `plugin.lock`, or is not the tree the lock pins. The factory home holds no area's state.

## Roles

| Role | Done by | Notes |
| --- | --- | --- |
| Requester | a person | Puts item files in `inbox/`; `roles.requester` can only be `person` |
| Builder | an agent (`agents/builder.md`), or a person with `roles.builder: person` | In a throwaway clone; never merges or judges. A person: held `needs-person`, commits in its own clone `.factory/person/<id>` (no session can reach it), then `site-run` |
| Checker | a fresh agent (`agents/checker.md`), or a person with `roles.checker: person` | Sees the item, the diff and the kind's Checks. A person: held `needs-review`, then `site-verdict` |
| Finisher | the `site-run` script | Merges, exports, or pushes and opens a pull request (push-pr); never an agent |
| Approver | a person | `site-approve`; no agent can. `roles.merger: person` makes merge red, so every merge waits for it |
| Dropper | a person | `site-drop`; no agent can |
| Recipe owner | a person | edits, commits and approves factory.md (`site-approve --site-file`); closes proposals with `site-proposals`; the factory never edits factory.md |
