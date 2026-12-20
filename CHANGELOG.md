# Changelog

## v1.0.0

The factory now runs real work end to end, runs its own v1 project from files and starts its own sessions. Still macOS only.

- D01: the prepare fix (PR #20) is merged and installed, with the CI time cap raised so the slow prepare test is no longer killed.
- D02: CI finishes in under 10 minutes, runs once per commit, and uses the same `uv` version as the Mac; every test still runs.
- D03: the release scan takes its secret patterns and home-path rule from `lib/scan.py` (one, stronger list), and a test proves every secret kind is caught.
- D04: standing rules and process files without an owner quote are archived; the rest keep their source.
- D05: `factory-dashboard` is the one board: an all-areas strip, and "Waiting on you" built from every area's held items, from any folder.
- D06: projects and deliverables are plain files, handled by `factory-project` (`list`, `next`, `take`, `renew`, `release`, `hold`, `done`, `check`) with a registry of project folders.
- D07: the dashboard has a Projects section: goal, done count, and one row per deliverable with status, holder, lease and readiness.
- D08: `factory-project start` is a loop (code, not a Claude session) that starts one fresh Claude Code session per ready deliverable while the Mac has room, and keeps no state of its own.
- D09: an item in a pilot area went through the factory end to end with `push-pr`: prepare, build, check, owner approval, push, pull request, green checks, merged, done.

## v0.1.0

First version. Everything ran on one Mac (macOS only). The first release did not push or open pull requests; `push-pr` came after it.

### What it does

- Takes a piece of work (an item: a markdown file) and gets it done in a walled-off place called a site, which lives in one of your folders (an area).
- Each item goes through the same steps: an item check (is it clear enough?), a builder, a checker, then a finish step.
- The builder works in a throwaway clone of your repo. Your own repo is only changed by a normal merge of work the checker passed, or, for an area with a source, by a branch you approve.
- A read-only dashboard (`factory-dashboard`) shows where every item is. Every step writes one line to an append-only event log.
- One command logs an area into its own Claude account and checks the wall (`factory-login <area>`).
- One plugin install (`factory-install`); an area can pin its own copy of the plugin so its sessions load a fixed version.

### Safety

- **The wall.** Every Claude session runs inside a macOS sandbox with deny-by-default reads and writes. A session cannot see another area, the factory's own state, your keychain, your shell setup or other login files. No connectors or outside servers are loaded in sessions. `site-check-wall` tests the wall row by row and says which rows are open.
- **The site file approval.** An area brings one committed file, `factory.md`, with its recipe and settings. Nothing runs from it until you approve it by its hash (sha256). It is read from the trusted main branch, plain ASCII only (no look-alike or invisible characters), and any change needs a new approval.
- **Deny paths.** Each area can list paths its sessions must never read or write. A path that cannot be judged is refused, never allowed.
- **Kill-safe runs.** A run that is killed, crashes or loses power leaves nothing half-done: the next run picks the item up again, sweeps only the processes it started, and holds an item as stuck after repeated tries. Locks are released by the system if a run dies.
- **Approval levels.** Merging needs approval according to its level; a person approves with `site-approve`. Each area can set "keeps working" checks that must pass before a merge.
- **Known gap.** Claude Code itself re-opens the real `~/.gitconfig` and the session's temp folder for reading; the static wall rows can't see this, and a live check for it is not built yet.
- **Nothing is deleted.** `site-drop` archives an item and everything about it.

### Running many items (the queue)

- `site-run --all` works through the inbox until nothing runnable is left, one item at a time.
- `site-add` puts an item file in the inbox without overwriting anything.
- A usage limit holds the item until the limit resets, and a missing login holds it as needs-login. Both are one alert each. An API outage stops the run instead of burning retries.

### Friction proposals

- When a run is blocked (a refused command, tool or path, or an item too unclear to build), the factory writes a proposal: what blocked it, and a suggested change to `factory.md` drafted by a session with no tools. It is never applied.
- `site-proposals` lists them; you change `factory.md` yourself (and approve it), then mark the proposal `done`, or `no` to decline. Both archive it. Repeats add to one proposal's count.

### Alerts

- When an item needs you (held, needs approval, merged at amber, stopped by a time limit) the area sends one short message, once per item and state, with the exact command to run next.
- Hooks: Discord webhook, ntfy topic, or a plain log file. Each area has its own; there is no shared setup. `factory-notify setup` reads the address without echoing it and never prints it; `factory-notify test` sends a test message.
- Messages carry fixed fields only: never an item title or anything an agent wrote. Nothing can ping anyone.
- A Discord area also gets one view-only board message (Queued, Building, Checking, Held, Done) that is edited in place.
- A failed alert never fails or slows a run.

### Areas' own way

- Words: each area can use its own words for things.
- Conventions: a `## Conventions` section in the area's `factory.md` tells the builder how that area does things.
- Deny paths: a `## Deny paths` section (see Safety).
- Stages: a `## Stages` section adds the area's own stages after building or after checking-work, each done by an agent (a checker-like session) or a person (held `needs-stage` until `site-approve --stage`). The core stages, their order and their checks can't be removed, renamed, skipped or reordered.
- Roles: `roles.builder`, `roles.checker` and `roles.merger` may each be a person instead of an agent. A person checker gives the verdict with `site-verdict`; a person builder commits in their own clone; a person merger makes every merge need `site-approve`.
- Checks for every kind: a `### Every kind` block whose checks are judged for every item.
- Kinds of work, approval levels and settings all live in the same site file.
- `site-new` makes a folder an area (state in `<area>/.factory/`, kept out of git); `site-migrate` moves an old site into an area once.

### Tools (all in `bin/`)

`site-new`, `site-add`, `site-run`, `site-approve`, `site-verdict`, `site-drop`, `site-proposals`, `site-migrate`, `site-check-wall`, `recipe-check`, `item-check`, `factory-config`, `factory-event`, `factory-notify`, `factory-dashboard`, `factory-install`.

Tests: `tests/run-all.sh --noclaude` runs the whole suite with no Claude on the machine (a stand-in Claude is built for the tests that need one). Python is formatted and linted with ruff.
