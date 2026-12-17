# Migrate an old site into an area (one time)

For a site made before areas (`<old-home>/sites/<site>/`, old home = `~/.agent-factory`). `site-migrate` is a one-time tool: it copies, it never changes or deletes anything in the old home.

```mermaid
flowchart LR
  a["1. site-migrate old site area"] --> b["2. type the hash"] --> c["3. log in, check the wall"] --> d["4. site-migrate ... --copy-state"] --> e["5. site-approve held items"] --> f["6. archive the old home by hand"]
  classDef you fill:#fde7d9,stroke:#c0612b
  class b,c,e,f you
```

## 1. Make the area

Stop every run in the old home first. The area folder must not exist, or be empty, and follow the same rules as `site-new` (under a folder the wall denies, not in a scratch or temp folder).

```sh
site-migrate ~/.agent-factory test ~/factory-test-areas/test
```

It makes a git repo seeded from the old trusted repo's main (a clone, no remote kept), writes `factory.md` = the old `recipe.md` plus `site.yaml` as a `settings:` block, checks it as `recipe-check` does, commits it on main, and runs `site-new`. It refuses a site with a `source:`, an unknown or doubled setting, a recipe with its own `settings:`, or any character that is not printable ASCII (it names the line), and makes nothing then.
If it is killed after the area folder appears, run `site-new <area>` and carry on. A `.<name>.migrating-*` folder next to the area is a left-over: look at it, move it aside.

## 2. Type the hash yourself

The tool never approves. It prints the sha256 and the exact command; read `factory.md`, then:

```sh
site-new ~/factory-test-areas/test --approve-site-file <sha256>
```

## 3. Log in, check the wall

```sh
CLAUDE_CONFIG_DIR=~/factory-test-areas/test/.factory/config claude   # /login, /exit
site-check-wall ~/factory-test-areas/test
```

## 4. Copy the state

```sh
site-migrate ~/.agent-factory test ~/factory-test-areas/test --copy-state [--notify]
```

Copies (never moves) `items/`, `inbox/`, `archive/dropped/` and the item refs `refs/factory/*` into `<area>/.factory/`. Not copied: the login, locks, work clones, events. `notify.json` is copied only with `--notify`; without it the area has no alert hook yet (`factory-notify`). It prints `old N / now in the area N` and lists every file with its sha256 in `.factory/archive/migrate-<site>-<time>.txt`. A difference is an error. A rerun skips identical files and refuses different ones.

## 5. Held items

An item held `needs-approval` stays held with its ref: `site-approve <area> <item>`, then `site-run <area> <item>`.

## 6. Archive the old home (by hand, not by the tool)

Only once every migrated area runs. Rename, never delete, and compare counts:

```sh
find ~/.agent-factory -type f | wc -l
mv ~/.agent-factory ~/.agent-factory-archive-$(date +%Y%m%d)
find ~/.agent-factory-archive-$(date +%Y%m%d) -type f | wc -l   # same number
```
