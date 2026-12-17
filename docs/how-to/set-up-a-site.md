# Set up a site

About 10 minutes. You need: a Mac with Claude Code installed and git. No GitHub account or token.

```mermaid
flowchart LR
  s1["1. Get the plugin"] --> s2["2. site-new"] --> s3["3. Edit the recipe"] --> s4["4. Log Claude in"] --> s5["5. Check the wall"]
  classDef you fill:#fde7d9,stroke:#c0612b
  class s4 you
```

The orange step needs you at a login screen. The rest are one command each.

## 1. Get the plugin

```sh
export PATH="$HOME/Projects/eoin-james/agent-factory/bin:$PATH"   # your checkout's bin/
factory-install
```

`factory-install` copies the committed plugin to `~/.agent-factory/plugin/`; sessions load that copy, never your working folder. Run it again after each change you commit.

## 2. Make the site

```sh
site-new <site name>                      # a site with its own empty repo, merged locally
site-new <site name> --source <abs path>  # a site that works on your own git repo
```

With `--source`, the site's `site.yaml` gets `source:` and `finish: export`: the factory fetches from your repo and hands approved work back as branch `factory/<item>`; it never pushes. Safe to run twice.

```
~/.agent-factory/sites/test/
├── recipe.md    the site recipe, from the blank one; edit it
├── site.yaml    settings (empty to start; `source` and `finish: export` if made with --source)
├── inbox/       drop items here
├── repo/        trusted repo (bare)   work/  throwaway clones   runs/  records
└── config/      the site's own Claude folder (login, wall settings)
```

## 3. Edit the recipe

Open `recipe.md`, name the kinds of work, set budget and levels. See [site recipe](../site-recipe.md). Then `recipe-check <site>` prints `OK` or one line per problem.

## 4. Log Claude in for this site

Each site has its own Claude login, so it starts logged out.

```sh
CLAUDE_CONFIG_DIR=~/.agent-factory/sites/test/config claude
```

Type `/login`, finish in the browser, then `/exit`.

## 5. Check the wall

```sh
site-check-wall test
```

Every row should say `blocked`. A row that says `OPEN` names what leaks: don't run items until it is fixed. `not tested (not logged in)` means do step 4 first.

| Row (some of them) | Expected |
| --- | --- |
| Claude's file tool reads outside the working folder | blocked |
| A shell command reads another folder, `~/Projects`, or your keychain login | blocked |
| `git push`, `gh`, `git merge` | blocked |
| The session sees none of your tokens or keys | blocked |
| Your hooks, plugins, memory and CLAUDE.md load in the site | blocked |

Next: [run an item](run-an-item.md).
