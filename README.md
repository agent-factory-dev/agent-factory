# Agent Factory

A Claude Code plugin that takes pieces of work (items) and gets them done in walled-off places called sites. A site lives in an **area**: a folder of yours (usually a git repo), whose factory state is its own `.factory/` folder. Nothing lists areas; no area knows another. Everything runs on this Mac. No GitHub board, issues, pull requests or pushes.

```mermaid
flowchart LR
  you([You]) -- "drop an item file<br/>in inbox/" --> run

  subgraph siteA["Area A (walled off, state in A/.factory)"]
    run["site-run"] --> check["item check"] --> build["builder"] --> verify["checker"]
    verify -- "PASS" --> fin{"finish step"}
    fin -- "no source" --> merge["merged into the site's own main"]
    fin -- "source" --> appr["wait for site-approve"] --> exp["branch factory/item<br/>in your repo"]
    recipe["factory.md<br/>words, conventions, deny paths, kinds, levels, budget, settings"] --> run
  end

  siteA ~~~ siteB["Area B (can't see A)"]
```

| Term | Means |
| --- | --- |
| Claude Code | Anthropic's program that runs Claude agents. A **plugin** is an add-on for it |
| Site | One walled place with its own recipe, login, repo copy and rules. It can't see other sites |
| Area | The folder a site lives in. Its state is `<area>/.factory/` (excluded from git in `.git/info/exclude`); every command takes the area's path, or runs from inside it |
| Site file | The one file an area brings (`factory.md`, committed in the area): its recipe and settings. You approve it by its sha256 |
| Item | One piece of work, a markdown file dropped in the site's `inbox/` |

Every word is in the [glossary](docs/glossary.md). Later, not built: a GitHub board and pull requests.

## Start here

| I want to | Read |
| --- | --- |
| See how one item gets done | [How it works](docs/how-it-works.md), or the [animated explainer](docs/explainer/) (rebuild: `python3 -I docs/explainer/build.py`) |
| Set up a site | [Set up a site](docs/how-to/set-up-a-site.md) |
| Update an area's plugin | [Update the plugin](docs/how-to/update-the-plugin.md) |
| Migrate an old site (one time) | [Migrate a site](docs/how-to/migrate-a-site.md) |
| Hand a site an item | [Run an item](docs/how-to/run-an-item.md) |
| Write or change a recipe or settings | [Site recipe](docs/site-recipe.md) |
| See the folders and the config | [Structure](docs/structure.md) |
| Know what a log line means | [Events](docs/events.md) |
| See what was removed | [Cuts](docs/cuts.md) |

## Commands (all in `bin/`)

| Command | Does |
| --- | --- |
| `site-new` | Makes a folder an area: its `<area>/.factory/` (`--rebind` after the area moved) |
| `site-add` | Puts an item file in the area's inbox (never overwrites) |
| `site-migrate` | One time: moves an old site (before areas) into a new area; `--copy-state` copies its items and refs ([how-to](docs/how-to/migrate-a-site.md)) |
| `site-run` | Runs one item through the site; `--all` runs the queue until nothing runnable is left |
| `site-approve` | A person approves an item held `needs-approval`, or (`--stage`) one held `needs-stage` at an area's person stage |
| `site-verdict` | A person gives the checker's verdict on an item held `needs-review` (`roles.checker: person`) |
| `site-drop` | A person drops an item: everything about it is archived, nothing deleted |
| `site-proposals` | Lists the friction proposals (what blocked a run, and a suggested factory.md change, never applied); `<id> done` or `<id> no` archives one |
| `site-check-wall` | Tests the wall around a site |
| `recipe-check` | Checks a recipe against the core |
| `item-check` | Says whether an item is clear enough to build |
| `factory-config` | Prints a setting in force |
| `factory-event` | Writes one event line |
| `factory-notify` | `setup [<area>]` saves the area's Discord webhook (or `--ntfy`); `test [<area>]` sends one test message |
| `factory-dashboard` | Serves the read-only dashboard on 127.0.0.1:7419 |
| `factory-install` | Copies the committed plugin to `~/.agent-factory/plugin/` (the source); `--area <area>` pins a copy in the area, which its sessions load |
