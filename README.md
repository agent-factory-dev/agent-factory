# Agent Factory

Let Claude agents work through a queue of small coding jobs while you do something else. A builder agent does each job in a throwaway copy of your repo, a separate checker agent reviews it, and only a PASS is merged, or held for you to approve. Each project folder is sandboxed, so its agents can't see your other projects, your home folder or your logins.

Status: v1.0.0, macOS only. Runs on your Mac. With `finish: push-pr`, it pushes an item's branch and opens a pull request after your approval; it never merges it.

![The dashboard of a demo area: two items done, one held for a person, the "Waiting on you" list with the next command for each](docs/img/dashboard.png)

*The dashboard of a throwaway demo area: two jobs merged, one held because it was too vague to build.*

```mermaid
flowchart LR
  you([You]) -- "item file<br/>(one job)" --> area
  subgraph area["Area: one folder of yours, sandboxed"]
    direction LR
    b["Builder<br/>(works in a<br/>throwaway clone)"] --> c["Checker<br/>(a separate session,<br/>only reads)"]
    c -- "SEND BACK" --> b
  end
  c -- "PASS" --> lvl{"Does the merge<br/>need you?"}
  lvl -- "no (amber)" --> merge["Merged into the area's<br/>trusted main; you are told"]
  lvl -- "yes (red)" --> appr["Held until you approve<br/>(site-approve)"]
  other["Any other area:<br/>its agents can't see this one,<br/>and this one's can't see it"]
```

## Words used here

| Word | Means |
| --- | --- |
| Claude Code | Anthropic's command-line program that runs Claude agents. A **plugin** adds agents and skills to it |
| Area | A folder of yours (usually a git repo) the factory works in. Its state lives in `<area>/.factory/`, kept out of git. Nothing lists areas, and no area knows another |
| Site file | `factory.md`, committed in the area: its kinds of work, checks and settings. Nothing runs until you approve it by its sha256 hash |
| Item | One piece of work: a markdown file with a title and "Done when" lines |
| Builder, checker | Two separate Claude sessions. The builder changes code; the checker only reads and gives a verdict |
| Wall | The macOS sandbox and settings around every session in an area (below) |
| Level | How much a step needs you: green (just do it), amber (do it and tell you), red (wait for your approval). A merge is amber at least |

Older docs and the dashboard say "site"; it means the same as area.

Every other word is in the [glossary](docs/glossary.md).

## Quickstart

You need: macOS, [Claude Code](https://docs.anthropic.com/en/docs/claude-code) (`claude` on your PATH), Python 3.12 or newer as `python3`, and git. The tests also need a C compiler (`cc`, from the Xcode command line tools).

**1. Install.** From inside a clone of this repo (`cd` into it):

```sh
export PATH="$PWD/bin:$PATH"   # for this terminal only
factory-install                # copies the plugin to ~/.agent-factory/plugin/ (set AGENT_FACTORY_HOME for another place)
```

**2. Make an area.** Pick a folder of yours, usually a git repo with a `main` branch, e.g. `~/code/my-project`. `site-new` refuses temp folders, `/opt/homebrew` and other folders every area's sessions share ("put the area elsewhere").

```sh
site-new ~/code/my-project              # makes .factory/ (kept out of git via .git/info/exclude) and a template factory.md
cd ~/code/my-project && git add factory.md && git commit -m "Add factory.md"
site-new ~/code/my-project              # prints factory.md and its sha256
site-new ~/code/my-project --approve-site-file <sha256>   # you read it, then type the hash
factory-install --area ~/code/my-project                  # pins the plugin copy this area's sessions load
```

The second `site-new` ends with a "plugin: none yet ... factory-install --area" line. That is a hint for the last command of this step, not an error.

A plain folder (not a git repo) gets `factory.md` in its first commit, so skip the `git` line there. To have the work handed back as a branch in another repo of yours, use `site-new <area> --source <path>` ([set up a site](docs/how-to/set-up-a-site.md)).

**3. Log in once for the area** (needed for real runs). The agents' Claude login is kept apart from yours, in the area:

```sh
factory-login ~/code/my-project    # finish in the browser; then it checks the wall (about 40 s): no row should say OPEN
site-check-wall ~/code/my-project  # the full table, any time; before login, rows that need a live session say "not tested (not logged in)"
```

**4. Add an item.** The file name without `.md` is the item id (`greeting.md` is `greeting`). An item needs a title line, what to change and where, and "Done when" lines that a command or a look can check; a short item check (a Claude session) asks questions about anything it cannot tell (`Kind: <name>` is an optional line). Copy [templates/item.md](templates/item.md) (its Why and "Not in this item" sections are optional), or write:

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
site-run ~/code/my-project --all           # the whole queue, one item at a time
```

A passed item is merged into the main of the area's trusted copy, `<area>/.factory/repo` (see it with `git --git-dir <area>/.factory/repo log main`), and you are told (the alert goes to `<area>/.factory/notify.log`, or to Discord or ntfy once set up in step 8). An item too vague to build is held `unclear`. Its questions are in the item check record, `<area>/.factory/items/<item>/runs/<item>-check-*.md` (under "Reasons"). To release the hold, edit `<area>/.factory/items/<item>/item.md` to answer them, then `site-run <area> <item>`. Each run leaves a record in `<area>/.factory/items/<item>/runs/`.

No login yet? Try the flow with the stand-in `claude` the tests use (it needs a C compiler). It makes no Claude calls and only commits a placeholder file, `stub-<item>.txt`:

```sh
bash tests/make-stub-claude.sh /tmp/stub-claude
FACTORY_CLAUDE=/tmp/stub-claude site-run ~/code/my-project --all
```

Until alerts are set up (step 8), each run prints a `notify: no notifications set up (...)` line on stderr; the alert itself is written to `<area>/.factory/notify.log`.

**6. Approve.** In a default area a merge is amber, so nothing waits at red and you can skip this step. It applies to an area with `--source` (an export is always red), or one whose `factory.md` sets `merge: red` under `approvals:` (or makes the merger a person). Then an item is held for you:

```sh
site-approve ~/code/my-project greeting    # approves the exact commit the checker passed
site-run ~/code/my-project greeting        # finishes it
```

With `finish: push-pr` in `factory.md` (a git area with an `origin` remote), the approval leads to a pull request instead of a local merge: `site-run` scans every commit it would push, pushes the item's branch to `origin` with your own git login and opens the pull request with `gh` (push-pr; `Closes #N` when the item has an `Issue: #N` line). It never merges it: you do, and the next `site-run` marks the item done ([finish/push-pr](finish/push-pr/README.md)).

**7. Watch.** `factory-dashboard`, then open http://127.0.0.1:7419 (read-only; `--port N`, or `FACTORY_PORT`, for another port). It shows every area's events from `$AGENT_FACTORY_HOME/events` (default `~/.agent-factory/events`) and works from any folder; run it from inside an area folder to also list that area's items waiting on you and their scores.

**8. Alerts (optional).** Without setup, alerts go to `<area>/.factory/notify.log`. For a Discord channel: `factory-notify setup ~/code/my-project` (paste the webhook address; it is never printed), then `factory-notify test ~/code/my-project`. Each alert is one line with the next command; a Discord area also gets one board message, edited in place ([what it looks like](docs/how-it-works.md#discord-board-libboardpy)).

## How the wall works

- Every session runs inside Claude Code's macOS sandbox. It can read only its own area's work folder, its pinned plugin copy and the system folders tools need, and write only its work folder and temp folder. Your home folder, other areas, `~/.claude`, the keychain and the area's own login are blocked.
- Each area has its own Claude config folder, so your own hooks, plugins, memory and CLAUDE.md never load. No tokens or keys are in its environment. Builder and checker can't `git push`, `git merge`, run `gh`, or use WebFetch, curl or wget; the sandbox allows no network hosts for shell commands.
- The builder works in a throwaway clone. A script, not an agent, reads the real diff, refuses changes to denied paths (`factory.md`, `.factory`, ...), and does the merge.

Known gap: Claude Code itself re-opens the real `~/.gitconfig` and the session's temp folder for reading, whatever the sandbox says. The wall is a macOS sandbox meant to stop mistakes and wandering agents; it is not a separate Mac user.

| Proof | What it shows |
| --- | --- |
| `site-check-wall <area>` | One row per way out, each `blocked`, `OPEN` or `not tested` with why. A probe it can't read counts as `OPEN` |
| `site-run` | Checks the wall's settings before every item and refuses to run if any row is `OPEN` |
| [tests/](tests/) | `tests/test_09_wall.sh` checks that rows say `OPEN` when a gap is opened. `tests/test_16_live_probe.sh` asks a real logged-in session to read a denied file |
| [Proof run](docs/proof-milestone-1.md) | A real builder on a real item with every row blocked (an earlier version) |

Details: [how it works](docs/how-it-works.md#the-wall-around-a-site).

## What an area can set

All in `factory.md` ([site recipe](docs/site-recipe.md)). It can add to the core rules, never loosen them.

| Part | What it does |
| --- | --- |
| Words | The area's own names for things (`item: story`), shown on the dashboard and in messages |
| Conventions | `- Word:` and `- Rule:` lines the builder and checker get as the area's own rules |
| Deny paths | Globs no builder may change (`infra/**`), on top of the fixed ones |
| Stages | Extra stages after building or after checking, done by an agent or a person |
| Roles | Make the builder, checker or merger a person instead of an agent |
| Kinds of work | Types of item, each with the checks the checker judges |
| Levels | Raise a step's level (make every merge wait for you), never lower it |

When a run is blocked, the factory writes a **proposal**: what blocked it and a suggested `factory.md` change. It never applies one; `site-proposals` lists them.

## Read more

| I want to | Read |
| --- | --- |
| See how one item gets done | [How it works](docs/how-it-works.md), or the [animated explainer](docs/explainer/) |
| Set up an area | [Set up a site](docs/how-to/set-up-a-site.md) |
| Hand it an item | [Run an item](docs/how-to/run-an-item.md) |
| Update an area's plugin | [Update the plugin](docs/how-to/update-the-plugin.md) |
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
| `site-run` | Runs one item; `--all` runs the queue until nothing runnable is left; with push-pr it first settles items whose pull request merged or closed |
| `site-approve` | Approves an item held `needs-approval` (with push-pr: the push and its pull request); `--stage` one held at a person stage; `--site-file` a changed `factory.md`; push-pr: `--red <sha>` a change to `.github/**` (shown first), `--scan [<sha>]` shows the findings of an item held `scan-finding` and waives them for that one commit |
| `site-verdict` | A person checker's verdict on an item held `needs-review` |
| `site-drop` | Drops an item: everything about it is archived, nothing deleted |
| `site-proposals` | Lists the friction proposals; `<id> done` or `<id> no` archives one |
| `factory-setup` | `cd <repo> && factory-setup` (installed by `factory-install`, in `~/.agent-factory/plugin/current/bin/`): the whole setup from inside the repo, step by step (area, approval, plugin pin, login and wall check, bot, a Discord test); safe to rerun; log in `.factory/setup.log`. `--yes`, `--no-discord` are for tests |
| `factory-login` | Logs the area into its own Claude account (`claude auth login`), confirms it, then runs the wall check |
| `site-check-wall` | Tests the wall around an area, row by row |
| `recipe-check` | Checks a site file against the core rules |
| `item-check` | `item-check [--stdin] [<area>] <item-file>`: says whether an item is clear enough to build (exit 0 passes, 1 held with questions) |
| `factory-config` | Prints a setting in force |
| `factory-event` | Writes one event line |
| `factory-bot` | The Discord bot: `setup`, `import`, `add <area>`, `invite`, `run`. It makes each area's channel and board, posts alerts, and takes your button taps ([bot/README.md](bot/README.md)) |
| `factory-notify` | `setup` saves the area's Discord webhook (or `--ntfy`); `test` sends one test message |
| `factory-dashboard` | Serves the read-only dashboard on 127.0.0.1:7419 |
| `factory-project` | `list`, `next`, `take`, `renew`, `release`, `hold`, `done`, `check`, `add`: reads a project folder of deliverable files and claims and proves them ([docs/projects.md](docs/projects.md)) |
| `factory-install` | Installs the plugin on this Mac; `--area <area>` pins a copy in one area |
| `factory` | The v1 command line, being built beside the commands above: `factory --help` lists its commands ([docs/v1/README.md](docs/v1/README.md)) |

Also in `bin/`: `site-migrate`, a one-time tool for setups from before areas.

## Tests

```sh
tests/run-all.sh --noclaude                # the whole suite with no Claude on the machine (a stand-in is built)
```

Python is checked with ruff. See [CHANGELOG.md](CHANGELOG.md) for what is in this version.

## License

MIT. See [LICENSE](LICENSE).
