# Agent Factory

A Claude Code plugin for macOS that hands a piece of work to Claude agents and only keeps the result if a second agent checks it. You write a short task file (an **item**). A **builder** agent does the work in a throwaway copy of your repo. A separate **checker** agent reads the change and says PASS or SEND BACK. Only then does a script merge it, or hold it for you. Each project folder (an **area**) is walled off: its agents can't see your other projects, your home folder or your logins. It exists so you can let agents work through a queue of small jobs without watching every step, and without trusting them with more than one folder.

Everything runs on your own Mac. No GitHub board, issues, pull requests or pushes.

```mermaid
flowchart LR
  you([You]) -- "item file" --> area
  subgraph area["Area: one folder of yours, walled off"]
    direction LR
    b["Builder<br/>(walled session,<br/>throwaway clone)"] --> c["Checker<br/>(fresh walled session)"]
    c -- "SEND BACK" --> b
  end
  c -- "PASS" --> lvl{"Level"}
  lvl -- "amber" --> merge["Merged into the area's<br/>trusted main (you are told)"]
  lvl -- "red" --> appr["Held until you approve<br/>(site-approve)"]
  area ~~~ other["Another area<br/>(can't see this one)"]
```

![The dashboard of a demo area: two items done, one held for a person, the "Waiting on you" list with the next command for each](docs/img/dashboard.png)

*The dashboard of a throwaway demo area, run with the stand-in Claude the tests use.*

## Words used here

| Word | Means |
| --- | --- |
| Claude Code | Anthropic's command-line program that runs Claude agents. A **plugin** adds agents and skills to it |
| Area | A folder of yours (usually a git repo) the factory works in. Its state lives in `<area>/.factory/`, kept out of git. Nothing lists areas, and no area knows another |
| Site file | `factory.md`, committed in the area: its kinds of work, checks and settings. Nothing runs until you approve it by its sha256 hash |
| Item | One piece of work: a markdown file with a title and "Done when" lines |
| Builder, checker | Two separate Claude sessions. The builder changes code; the checker only reads and gives a verdict |
| Wall | The macOS sandbox and settings around every session in an area (below) |
| Level | How much a step needs you: green (just do it), amber (do it and tell you), red (wait for your approval) |

Every other word is in the [glossary](docs/glossary.md).

## Never crosses over

"Walled" means a session started for one area can read only that area's work folder, its own pinned copy of the plugin, and the system folders tools need. It can write only to its work folder and temp folder. It can't read another area (a sibling, or one that holds it), your home folder, your `~/.claude` setup, your keychain login, or its own area's login, alert hook and trusted repo. It gets no tokens or keys in its environment, can't reach the network from a shell, and can't `git push`, `git merge` or run `gh`.

How that is done, in short ([details](docs/how-it-works.md#the-wall-around-a-site)):

- Every session runs inside Claude Code's macOS sandbox. Its read block covers every place an area can live (`/Users`, `/Volumes`, `/private`, `/opt`, `/home`, `/srv`, `/mnt`) and re-opens only this area's own folders. That is why it needs no list of areas.
- Each area has its own Claude config folder (its own login, settings and history), so your own hooks, plugins, memory and CLAUDE.md never load.
- The builder works in a throwaway clone. Its commits come back as a git bundle and are checked by the script, never taken from what an agent says.
- **Deny paths**: after every builder turn, `site-run` reads the real diff and sends the change back if it touches a path the area denies. Some paths are always denied (`factory.md`, `.factory`, `.gitmodules`, `.gitattributes`).

How it is proven:

| Proof | What it shows |
| --- | --- |
| `site-check-wall <area>` | One row per way out (another area, your home folder, the keychain, hooks, plugins, memory, `git push`, tokens in the environment, Discord and ntfy from a shell, ...). Each says `blocked`, `OPEN: what leaks`, or `not tested` with why. A probe it can't read counts as `OPEN`, never `blocked` |
| `site-run` | Runs the static wall rows before every item, and refuses to run if any row is `OPEN` |
| Tests in [tests/](tests/) | `tests/test_09_wall.sh` checks the rows, including that they say `OPEN` when a gap is opened or a probe is tampered with; other tests check deny paths on the real diff (renames, symlinks, submodules) and that each area's builder gets only its own words and paths. `tests/test_16_live_probe.sh` asks a real logged-in session to read a denied file and checks it is refused (it runs only when you point it at a logged-in area) |
| [Proof run](docs/proof-milestone-1.md) | A real builder on a real item, with every wall row blocked (an earlier version, before areas) |

Known gaps, said plainly: Claude Code itself re-opens the real `~/.gitconfig` and the session's temp folder for reading, whatever the sandbox says; the static rows can't see this, and a live check for it is not built yet. The wall is meant to stop mistakes and an agent wandering off. It is not a separate Mac user.

## Quickstart

You need: macOS, [Claude Code](https://docs.anthropic.com/en/docs/claude-code) (`claude` on your PATH), Python 3.12 or newer as `python3`, and git. The tests also need a C compiler (`cc`, from the Xcode command line tools).

**1. Install.** From a clone of this repo:

```sh
export PATH="$PWD/bin:$PATH"
factory-install            # copies the plugin to ~/.agent-factory/plugin/ (only the source for each area's copy)
```

**2. Make an area.** Any folder of yours under your home folder, usually a git repo with a `main` branch:

```sh
site-new ~/code/my-project              # makes ~/code/my-project/.factory/ and writes a template factory.md
cd ~/code/my-project && git add factory.md && git commit -m "Add factory.md"
site-new ~/code/my-project              # shows factory.md and its sha256
site-new ~/code/my-project --approve-site-file <sha256>   # you read it, then type the hash
factory-install --area ~/code/my-project                  # pins the plugin copy this area's sessions load
```

A plain folder (not a git repo) gets `factory.md` in its first commit, so skip the `git` line there. To have the work handed back as a branch in another repo of yours, use `site-new <area> --source <path>` ([set up a site](docs/how-to/set-up-a-site.md)).

**3. Log in once for the area.** Each area has its own Claude login:

```sh
CLAUDE_CONFIG_DIR=~/code/my-project/.factory/config claude    # type /login, finish in the browser, then /exit
site-check-wall ~/code/my-project                             # every row should say blocked
```

**4. Add an item.** Copy [templates/item.md](templates/item.md), or write:

```markdown
# Add a greeting to the README

## Done when
- [ ] The last line of README.md is `Hello from the factory`.
- [ ] Nothing else changed.
```

```sh
site-add ~/code/my-project greeting.md     # copies it into the area's inbox; never overwrites
```

**5. Run.**

```sh
site-run ~/code/my-project                 # one item: the oldest in the inbox, or the one left unfinished
site-run ~/code/my-project --all           # the whole queue, one item at a time, until nothing runnable is left
```

Each run writes a record in `<area>/.factory/items/<item>/runs/`. By default a passed item is merged into the main of the area's trusted copy, `<area>/.factory/repo` (amber: you are told); see it with `git --git-dir <area>/.factory/repo log main`. An item too vague to build is held `unclear` with the item check's questions.

**6. Approve.** When an item is held at red (an area with a `--source`, or one that raised `merge` to red):

```sh
site-approve ~/code/my-project greeting    # approves the exact commit the checker passed
site-run ~/code/my-project greeting        # finishes it
```

**7. Watch.** From inside the area folder:

```sh
factory-dashboard                          # http://127.0.0.1:7419, read-only; --port N for another port
```

**8. Alerts.** Without setup, alerts go to `<area>/.factory/notify.log`. To get them in a Discord channel:

```sh
factory-notify setup ~/code/my-project     # paste the channel's webhook address; it is never echoed or printed
factory-notify test ~/code/my-project      # sends one test message
```

An alert is one line with the next command. A Discord area also gets one board message, edited in place. From the same demo area as the screenshot:

```
Board: demo
Queued: -
Building: -
Checking: -
Held:
  tidy-page (unclear): in the area folder: edit .factory/items/tidy-page/item.md, then site-run tidy-page
Done: fix-typo, add-greeting
Proposals: 1 open (site-proposals)
```

Messages carry item ids and fixed words only, never a title or anything an agent wrote, and they can't ping anyone.

## What an area can set

All in `factory.md` ([site recipe](docs/site-recipe.md)). It can add to the core rules, never loosen them.

| Part | What it does |
| --- | --- |
| Words | The area's own names for things (`item: story`), shown on the dashboard and in messages |
| Conventions | `- Word:` and `- Rule:` lines the builder and checker get as the area's own rules |
| Deny paths | Globs no builder may change (`infra/**`), on top of the fixed ones |
| Stages | Extra stages after building or after checking, done by an agent or a person |
| Roles | Make the builder, checker or merger a person instead of an agent |
| Budget | `items_per_day`: a cap on new items a day |
| Kinds of work | Types of item, each with the checks the checker judges |
| Levels | Raise a step's level (make every merge wait for you), never lower it |

When a run is blocked, the factory writes a **proposal**: what blocked it and a suggested `factory.md` change. It never applies one; `site-proposals` lists them.

## Read more

| I want to | Read |
| --- | --- |
| See how one item gets done | [How it works](docs/how-it-works.md), or the [animated explainer](docs/explainer/) (rebuild: `python3 -I docs/explainer/build.py`) |
| Set up an area | [Set up a site](docs/how-to/set-up-a-site.md) |
| Hand it an item | [Run an item](docs/how-to/run-an-item.md) |
| Update an area's plugin | [Update the plugin](docs/how-to/update-the-plugin.md) |
| Move an old site (one time) | [Migrate a site](docs/how-to/migrate-a-site.md) |
| Write a site file | [Site recipe](docs/site-recipe.md) |
| See the folders | [Structure](docs/structure.md) |
| Read a log line | [Events](docs/events.md) |
| Look up a word | [Glossary](docs/glossary.md) |
| See what was cut | [Cuts](docs/cuts.md) |

## Commands (all in `bin/`)

Every command takes the area's path, or runs from inside the area.

| Command | Does |
| --- | --- |
| `site-new` | Makes a folder an area (`--approve-site-file <sha256>` approves its site file; `--rebind` after the area moved) |
| `site-add` | Puts an item file in the area's inbox (never overwrites) |
| `site-run` | Runs one item; `--all` runs the queue until nothing runnable is left |
| `site-approve` | Approves an item held `needs-approval`; `--stage` one held at a person stage; `--site-file` a changed `factory.md` |
| `site-verdict` | A person checker's verdict on an item held `needs-review` |
| `site-drop` | Drops an item: everything about it is archived, nothing deleted |
| `site-proposals` | Lists the friction proposals; `<id> done` or `<id> no` archives one |
| `site-migrate` | One time: moves an old site (from before areas) into an area ([how-to](docs/how-to/migrate-a-site.md)) |
| `site-check-wall` | Tests the wall around an area, row by row |
| `recipe-check` | Checks a site file against the core rules |
| `item-check` | Says whether an item is clear enough to build |
| `factory-config` | Prints a setting in force |
| `factory-event` | Writes one event line |
| `factory-notify` | `setup` saves the area's Discord webhook (or `--ntfy`); `test` sends one test message |
| `factory-dashboard` | Serves the read-only dashboard on 127.0.0.1:7419 |
| `factory-install` | Installs the plugin on this Mac; `--area <area>` pins a copy in one area |

## Tests

```sh
tests/run-all.sh --noclaude                # the whole suite with no Claude on the machine (a stand-in is built)
```

Python is checked with ruff. See [CHANGELOG.md](CHANGELOG.md) for what is in this version.
