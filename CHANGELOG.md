# Changelog

## v0.3.0 (27 December 2026)

### New

- The factory is installed and updated as a Claude Code plugin, without a clone: the README has the commands, with one line that makes `factory` a command in the terminal and keeps working after an update.
- Messages name `factory` in place of `bin/factory`, and the installer prints the full path of `factory-bot`.
- The factory starts from a folder without git, such as an installed Claude Code plugin; before, it needed a git checkout.
- `factory status` shows the version and identity of the copy that runs, and says when the program it is asked of is another one.
- `factory --version` prints the version.
- `factory update <org>` runs newer code as the service: it tests the new copy first, watches it do real work, and puts the previous copy back by itself when the new one is not healthy.
- `factory status` says how the last update stands, and answers in one line when the service's launchd file is damaged.

### Fixed

- `factory update` and `factory status` show when an update was accepted or put back, and no longer the time it began.

## v0.2.0 (25 December 2026)

A new program with new commands, and an early version: commands, settings and names may still change. It replaces the prototype below: work now lives on a GitHub project board instead of in local files. macOS only.

### From ticket to merged code

- Takes tickets from the Ready column of a GitHub project board, by priority and then by age; one at a time unless set otherwise.
- A Claude session builds each change in a throwaway copy of the repository. It has no GitHub login, and code opens the pull request.
- A second Claude session checks the change: it runs it, tries cases of its own and compares what the builder says with what happens. Nothing it writes reaches the pull request.
- Code merges a change after a PASS from the checker and with green required tests, then closes the ticket. A commit added after the PASS is covered by the tests alone. A change to protected files, or in a repository without required tests, waits for a person to merge it.
- A change that fails the check or the tests goes back to the builder with the reasons, a limited number of times.
- Three kinds of ticket: Fix, Feature and Research. A Research ticket ends in a report, added by a pull request.
- `factory ticket file` files a ticket written by hand.

### From idea to ticket (can be switched off)

- `/agent-factory:braindump` in Claude Code turns loose notes into separate ideas and shows similar ones that exist already. The writer picks which to keep.
- Ideas are scored for value and size, compared for duplicates, and rewritten as tickets with "Done when" lines that can be checked.
- The Ready gate, which is code, refuses an incomplete ticket.
- Ideas that come from the factory's own sessions are not built until a person picks them.
- `/agent-factory:rethink` reworks an idea that did not become a good ticket.

### Control

- `factory pause`, `factory start` and `factory status`; a background service keeps the factory running.
- Limits, models and rules are in one settings file in the organization's private `factory-site` repository. A change takes effect at the next pass, without a restart.
- Each step in which the factory works has a time limit. A ticket that is stuck moves to Blocked with the reason and what is needed, or is tried again.
- After a crash or a restart the factory continues from what is on GitHub. A build that was running may start again. Time in which the Mac slept does not count towards a step's time limit.
- When Claude is down or its usage limit is reached, no new work starts until it is available again.
- A card moved by hand to a place that is not allowed is put back, with a comment that says why.

### Reports (optional)

- Discord, in three channels (what needs a person, the daily summary, the controls): a message when a ticket is blocked or needs a rethink, a daily summary that also lists changes waiting for a person to merge, and buttons to pause, start, retry and drop.
- An alert from an outside service (healthchecks.io) when the factory stops running.
- `factory summary --week`, and a weekly results page that the factory proposes as a pull request.

### Setup

- `factory install` sets up an organization: the `factory-site` repository, the settings, the project board and the background service. It lists the steps that only a person can do, and can be run again safely.
- The installer waits and goes on when GitHub fails on its side, and stops at a project board of the same name that somebody else uses.
- [docs/uninstall.md](docs/uninstall.md) says how to take the factory out of an organization again.

### Known limits

- One organization and one Mac. More than one ticket at a time has not been tested.
- Packages are installed only for Python projects with a `uv.lock` file. Each must be available as a wheel, and a project that is itself a package must list its build backend there.
- The Mac must stay on power with its lid open.
- The builder has no network access, so it cannot add a new package to a project.
- A private repository on GitHub's free plan cannot require tests, so a person merges its pull requests.
- The installer has been run on one new organization, and again after that organization was cleared, but not on one that is already in use.
- A build continues a `factory/<number>` branch that is left from an earlier installation. [docs/uninstall.md](docs/uninstall.md) says to delete those branches.

### Earlier code

The prototype is at the tag `archive/prototype`. The repository as it was before unused code was removed, with the project tool that built it, is at `archive/before-v0.2.0`.

## Prototype

An earlier program with other commands, tagged `v1.0.0` from 20 to 25 December 2026. It worked on files in local folders instead of a GitHub project board, and could start Claude sessions for its own list of tasks. v0.2.0 replaces it.

## v0.1.0

The first version of the prototype, for one Mac. It took a piece of work described in a markdown file, let one Claude session build it and a second one check it, both in a macOS sandbox, and merged the result after a person's approval. It did not push or open pull requests.
