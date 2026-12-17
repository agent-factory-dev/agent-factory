# Set up a site

About 10 minutes. You need: a Mac with Claude Code installed and git. No GitHub account or token.

```mermaid
flowchart LR
  s1["1. Get the plugin"] --> s2["2. site-new &lt;area&gt;"] --> s3["3. Edit the recipe"] --> s4["4. Log Claude in"] --> s5["5. Check the wall"]
  classDef you fill:#fde7d9,stroke:#c0612b
  class s4 you
```

The orange step needs you at a login screen. The rest are one command each.

## 1. Get the plugin

```sh
export PATH="<your checkout>/bin:$PATH"   # your checkout's bin/
factory-install
```

`factory-install` copies the committed plugin to `~/.agent-factory/plugin/`; sessions load that copy, never your working folder. Run it again after each change you commit.

## 2. Make the area

An area is a folder of yours that already exists, usually a git repo with a `main` branch.

```sh
site-new ~/areas/test                      # the trusted repo copies the area's main (or a plain folder's files); merged locally
site-new ~/areas/test --source <abs path>  # work on another git repo of yours
```

The site's state goes in `~/areas/test/.factory/`, and `/.factory/` is added to the area's `.git/info/exclude`
(nothing is committed). With `--source`, `site.yaml` gets `source:` and `finish: export`: the factory fetches from
that repo and hands approved work back as branch `factory/<item>`; it never pushes. Safe to run twice. Every other
command takes the area's path, or runs from inside the area. Moved the folder? Runs refuse until
`site-new --rebind <area>`.

```
~/areas/test/.factory/
├── id, path     the area's random id and real path
├── recipe.md    the site recipe, from the blank one; edit it
├── site.yaml    settings (empty to start; `source` and `finish: export` if made with --source)
├── inbox/       drop items here
├── repo/        trusted repo (bare)   work/  throwaway clones   items/  one folder per taken item
└── config/      the site's own Claude folder (login, wall settings)
```

## 3. Edit the recipe

Open `recipe.md`, name the kinds of work, set budget and levels. See [site recipe](../site-recipe.md). Then `recipe-check <area>` prints `OK` or one line per problem.

## 4. Log Claude in for this site

Each site has its own Claude login, so it starts logged out.

```sh
CLAUDE_CONFIG_DIR=~/areas/test/.factory/config claude
```

Type `/login`, finish in the browser, then `/exit`.

## 5. Check the wall

```sh
site-check-wall ~/areas/test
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
