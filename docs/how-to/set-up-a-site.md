# Set up a site

About 10 minutes. You need: a Mac with Claude Code installed and git. No GitHub account or token.

## The one-command path

Install the factory once (from a checkout: `bin/factory-install`). It puts the commands in `~/.agent-factory/plugin/current/bin/` (the Discord bot's uv environment is made there too, never in the checkout). If `~/.local/bin` exists and is on your PATH, `factory-install` links `factory-setup`, `factory-login`, `factory-bot`, `site-add`, `site-run`, `site-approve` and `factory-dashboard` there; it never makes that folder or edits a shell file. Otherwise run `~/.agent-factory/plugin/current/bin/factory-setup`, or add `alias factory-setup=~/.agent-factory/plugin/current/bin/factory-setup` to your shell file yourself.

Then run setup from inside the repo, never from the factory's own checkout: each site's setup, runner and bot run from the site's own folder, and nothing in one site's checkout reads or writes another site's folders.

```sh
cd ~/code/my-project && factory-setup
```

It does steps 2 to 4 below and the Discord part, asking `y/N` before each change and skipping what is done, so it is safe to run again. Needs `factory.md` already on the repo's `main` (the repo's own process adds it; `factory-setup` only reads it). It shows `factory.md` as the trusted repo holds it (odd characters escaped) with its sha256 and `prepare:` line, and approves it by that sha when you say y; if it changed after you approved it, it shows the change and asks again. It pins the plugin, logs in and checks the wall, then starts the bot for the nearest `.factory-bot/` above the repo (one bot per bot home; none there: it says to `mkdir <site folder>/.factory-bot` and run `factory-bot setup` from that folder) and sends one test message to the area's Discord channel. Each step is logged with its time to `.factory/setup.log`. The steps, one at a time, are below.

```mermaid
flowchart LR
  s1["1. Get the plugin"] --> s2["2. site-new &lt;area&gt;"] --> s3["3. Edit and approve factory.md"] --> s4["4. Log Claude in"] --> s5["5. Check the wall"]
  classDef you fill:#fde7d9,stroke:#c0612b
  class s4 you
```

The orange step needs you at a login screen. The rest are one command each.

## 1. Get the plugin

```sh
<your checkout>/bin/factory-install       # once; the installed commands are then the way (see above)
```

`factory-install` copies the committed plugin to `~/.agent-factory/plugin/`. That is only the source for each area's
own copy (step 2): no session loads it, and never your working folder. Run it again after each change you commit,
then update each area's copy ([update the plugin](update-the-plugin.md)).

## 2. Make the area

An area is a folder of yours that already exists, usually a git repo with a `main` branch.

```sh
site-new ~/areas/test                      # the trusted repo copies the area's main (or a plain folder's files); merged locally
site-new ~/areas/test --source <abs path>  # work on another git repo of yours
```

The site's state goes in `~/areas/test/.factory/`, and `/.factory/` is added to the area's `.git/info/exclude`
(nothing is committed). With `--source`, the path is written once to `.factory/source` (and `factory.md` must set `finish: export`): the factory fetches from
that repo and hands approved work back as branch `factory/<item>`; it never pushes. Safe to run twice. Every other
command takes the area's path, or runs from inside the area. Moved the folder? Runs refuse until
`site-new --rebind <area>`.

```
~/areas/test/.factory/
├── id, path     the area's random id and real path
├── source       the source repo's path (only if made with --source)
├── (approved site file)  your approved factory.md (sha256, git blob, time)
├── inbox/       drop items here
├── repo/        trusted repo (bare)   work/  throwaway clones   items/  one folder per taken item
├── plugin/, plugin.lock   the area's own pinned plugin copy and its lock (next step)
└── config/      the site's own Claude folder (login, wall settings)
```

Then pin the plugin in the area. Its sessions load only this copy:

```sh
factory-install --area ~/areas/test
```

`site-run` refuses until the copy is there, and again whenever it is not exactly what `plugin.lock` pins.

## 3. Edit and approve factory.md

`site-new` writes the template `factory.md` into the area if it is missing. A plain folder gets it in the first commit. In a git area, edit it, commit it, then run `site-new <area>` again. Name the kinds of work, set levels and `settings:`. See [site recipe](../site-recipe.md). `recipe-check <area>` prints `OK` or one line per problem.

Does the repo's own check need packages (`uv run --no-sync pytest`: inside the wall uv must not try to sync)? Sessions have no network, so add `prepare: uv sync --dev --frozen` to the front matter (only a frozen or locked `uv sync`; commit `uv.lock` and put `.venv/` in `.gitignore`). `site-run` runs it outside the wall for each new item clone of main, before the builder starts ([how it works](../how-it-works.md#prepare)). Third-party packages: wheels only, so an sdist-only dependency fails. Your own packages are built editable, offline, with the build backend pinned by hash in `uv.lock`: add it to a dependency group, e.g. `[dependency-groups] build = ["hatchling==1.27.0", "editables==0.5"]` and `[tool.uv] default-groups = ["build"]`, then `uv lock` (else prepare refuses). Checks in the wall: `uv run --frozen --no-sync pytest|ruff|ty` and `.venv/bin/python -m pytest` work there (a stop file the factory owns, `.factory/work/pyproject.toml`, written by `site-new`, stops uv looking above the clone), but tools that search upward for their config would reach the area root, which the wall hides, so the repo must hold a pytest config (pyproject `[tool.pytest.ini_options]`, `pytest.ini`...) and a ruff config (`ruff.toml`, `.ruff.toml` or `[tool.ruff]`) at its root. Existing areas: rerun `factory-setup` (or `site-new`) once to get the stop file and the Python folder. Python: if the repo pins one (`.python-version`) that the Mac's own python3 is not, install it once with `uv python install <version>` (as yourself): prepare uses your uv-managed Pythons, read-only, and never downloads one. `factory-setup` checks this before it says "Setup done" and stops with that command if the Python is missing. A failure holds the item `stuck`; its log is in `.factory/items/<item>/runs/`. With `prepare:` set, an item that changes `pyproject.toml`, `uv.lock` or the rest of the prepare set is a red merge: `site-approve <area> <item>` shows that diff first, then you type `site-approve <area> <item> --red <commit>`.

`site-new` then prints the file, its `prepare:` command (or `prepare: none`) and its sha256. Read it, then type the hash:

```sh
site-new ~/areas/test --approve-site-file <sha256>
```

A wrong hash is refused, and `site-run` refuses until you approve. If you change `factory.md` later, items are held `site-file-changed`: run `site-approve <area> --site-file` (it shows the diff, the `prepare:` command and the new sha256), read it, type `site-approve <area> --site-file <sha256>`, then `site-run <area> <item>`.

## 4. Log Claude in for this site

Each site has its own Claude login, so it starts logged out.

```sh
factory-login ~/areas/test
```

Finish in the browser. It then confirms the login (`claude auth status`) and runs the wall check (about 40 s), one line per step. Exit 0: logged in, no row `OPEN`.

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

## Discord (once per account)

The bot makes each area's channel, board and alerts. You do this once for the account, not per area.

1. Make a Discord server (one per account).
2. In a folder above your areas, make the bot home: `mkdir ~/Projects/<account>/.factory-bot`, and run the next command from that folder. `factory-setup` needs this folder (a `.factory-bot/` inside a repo never counts).
3. Run `factory-bot setup`. It prints these clicks, then asks for the token (hidden). `--guild` and `--owner` are optional: the bot finds the one server it joins, and uses the server's owner.

   1. Open discord.com/developers/applications
   2. New Application, name it, Create
   3. Bot (left menu)
   4. Reset Token, Yes, Copy
   5. Message Content Intent: on, Save Changes
   6. Paste the token at the hidden prompt of `factory-bot setup`
   7. Open the invite link it prints, pick the server, Authorize

4. If the link did not print, run `factory-bot invite` and open it.
5. `factory-setup` starts the bot for you (one per bot home, kept in `.factory-bot/bot.lock` and `bot.pid`). By hand: `factory-bot run`, left open; a second one on the same home refuses.

After that, every area is automatic: `site-new` registers the area and prints `Discord: the bot will make #<name> within a minute`. For an area you already made, run `factory-bot add <area>`. A channel you made by hand with the area's name is reused. Details: [bot/README.md](../../bot/README.md).

Next: [run an item](run-an-item.md).
