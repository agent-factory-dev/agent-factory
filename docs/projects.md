# Projects and deliverables

A **project** is a folder of plain files. A **deliverable** is one file in it that says what must be true when the work is done, how to prove it, and who holds it now. No session holds the plan: any session can stop, and another reads the file, its Log and its branch and carries on.

```
<project folder>/
  project.md          goal, the list of deliverables, rules (front matter: project, area)
  D01-<slug>.md       one deliverable
  D02-<slug>.md
```

`project.md` may set `project:` (the name used in events; default the folder name) and `area:` (the area name events are written under; default `agent-factory`).

## A deliverable file

Front matter keys:

| Key | Meaning |
|---|---|
| `id` | `Dnn`, the same as the file name |
| `title` | a few words |
| `status` | `open`, `claimed`, `held` or `done` |
| `claimed-by`, `claimed-at`, `expires` | who holds it, since when, until when (`none` when open) |
| `held-reason` | why it waits on the owner (`none` otherwise) |
| `needs` | ids that must be `done` first, e.g. `[D01, D03]` |
| `touches` | files and folders it changes; two deliverables with overlapping `touches` never run at once |
| `branch` | the branch its work lands on |

Sections: Promise, Done when (a `- [ ]` box per check, each with the command that proves it), Proof, Context, Not in scope, May do without asking, Ask the owner only if, Log.

## Commands

`factory-project <command> <folder> ...` (most commands take the folder first).

| Command | Does |
|---|---|
| `list [folder]` | every deliverable with status, holder, lease end and `READY` or why not; no folder lists every registered project |
| `next [folder]` | the ids any session may take now |
| `take <folder> <Dnn> <who>` | `open` (or a lapsed claim) to `claimed`, lease 3 hours |
| `renew <folder> <Dnn> <who>` | your claim: 3 more hours from now |
| `release <folder> <Dnn> <who>` | your claim back to `open` |
| `hold <folder> <Dnn> <who> "<why>"` | your claim to `held`, only for the file's "Ask the owner only if" list |
| `log <folder> <Dnn> <who> "<text>"` | add one Log line (`- <time> <who>: log: <text>`); you must hold the claim |
| `tick <folder> <Dnn> <who> <n>` | tick Done-when box `n` (1 = the first box in the file); you must hold the claim |
| `proof <folder> <Dnn> <who> "<text>"` | append the text under `## Proof`; you must hold the claim |
| `done <folder> <Dnn> <who>` | to `done`; refused while a box is unticked or Proof is empty |
| `check <folder>` | exit 0 when well formed; exit 1 with the problems: a missing `needs:` id, a cycle, an unknown status, no "Done when" or "Proof" |
| `add <folder>` | writes the folder's absolute path into the registry |

Ready now means: `open`, or `claimed` with a lease that has ended; every id in `needs` is `done`; and no live claim's `touches` overlaps. A `held` deliverable is taken again only after a Log line containing `owner:` follows its `hold:` line.

## One change, one commit, one event

Each change edits one file, adds one Log line, makes one commit of that file only (`git commit -- <file>`, so other staged work is never swept in) and writes one event (area from `project.md`, item `<project>-<Dnn>`: open is `queued`, claimed `building`, held `held` with reason `stuck`, done `done`). A `mkdir` lock at the repository root makes two changes at once safe on one Mac: of ten parallel `take` calls on one id, one wins.

If git cannot write inside Claude's sandbox (`.git/worktrees` is read-only there), the error says so: rerun that one command with the sandbox off.

`log`, `tick` and `proof` edit the file under the same lock and commit only that file, so ten sessions writing at once lose nothing and never collide on `index.lock`. A session uses them instead of editing the file by hand.

## Lease

3 hours. A claim that is not renewed lapses and the next `take` gets it; the Log records whose lease ended.

## Registry

`$AGENT_FACTORY_HOME/projects.json` (default `~/.agent-factory/projects.json`, mode 600) holds only `{"projects": ["<absolute folder>", ...]}`. The dashboard and the session starter read it, so no project path is in the code.

## The session starter

`factory-project start` is a loop, not a Claude session. Every 2 minutes it reads the registered projects and, for each ready deliverable, starts one fresh `claude -p` in its own git worktree (`.claude/worktrees/start-<Dnn>-<time>`, detached from `origin/main`). The brief is short: the project folder, the id, the name `starter:<host>-<pid>-<Dnn>`; the session reads `HOW-TO-PICK-UP.md` and claims, builds, proves and releases like any other.

| Rule | How |
|---|---|
| No state of its own | The deliverable files are the plan. A lock file per deliverable (`$AGENT_FACTORY_HOME/starter/locks/`) is inherited by the session, so a restarted starter sees one still running; the claim is the real lock. |
| Room is measured | A session starts only while the 1-minute load average is at most the core count and free memory is above 2 GB. After each start it waits 30 s and measures again. No count of sessions anywhere. |
| Usage limit | The newest session log is read with `lib/claude_result.py`; on a usage limit nothing starts until the reset time it gives (an hour if it gives none). |
| A session that dies | The next pass releases its item (Log line `release: session ended without finishing`), so another session can take it at once. It does so only when the claim is `starter:<this Mac>-<pid>-<Dnn>` and the item's lock file is free, which means the session's process is gone, whichever starter started it. This runs even during a usage-limit pause. Any other claim lapses after 3 hours. The starter never kills a session. |
| Continuing by hand | Take the item under another name (`take <folder> <Dnn> <your name>`), after a `release` under the old one if it is still claimed. A session resumed by hand under its `starter:` name does not hold the lock file, so the next pass would release its item. |
| Release limit | A deliverable released `FACTORY_STARTER_MAX_RELEASES` times (default 3) with no `tick`, `proof` or `owner:` line between them is held with reason `no progress after N releases` and nothing is started for it. The count comes from the Log's `release` lines (and `take` lines that retook a lapsed claim). The release of a dead session counts, unless its log shows a usage limit (Log line `release: session ended on a usage limit`). The starter keeps no state. The owner's `owner:` line starts the count again. |
| Fresh code | Before each start it runs `git fetch origin main` and makes the worktree from `origin/main`, so the repository needs an `origin` remote with a `main` branch. A failed fetch is logged and the last fetched `origin/main` is used. |
| Worktree | The brief names the worktree the starter made and tells the session to create its branch there (`git switch -c <branch>`), not a second worktree. |
| One starter | A second `start` exits at once. |

Commands:

| Command | Does |
|---|---|
| `factory-project start [--once]` | run the loop (`--once`: one pass, then exit) |
| `factory-project service install` | write `~/Library/LaunchAgents/com.agent-factory.starter.plist` and load it: `start` runs at login and is restarted on exit |
| `factory-project service status` | the launchd state (`state = running`, pid) |
| `factory-project service stop` | unload the job (the plist stays; `install` loads it again) |

Read the log: `$AGENT_FACTORY_HOME/logs/starter-service.log` (the starter's own lines: what it started, why it waited) and `$AGENT_FACTORY_HOME/logs/starter/<project>-<Dnn>-<time>.log` / `.err` (each session's output). Default home: `~/.agent-factory`.

Settings (environment, all optional): `FACTORY_CLAUDE` (the claude binary), `FACTORY_STARTER_PERMISSION_MODE` (default `auto`; empty for none), `FACTORY_STARTER_INTERVAL` (seconds between passes), `FACTORY_STARTER_MAX_RELEASES` (default 3), and three for the model:

| Setting | Default | Passed to `claude` as |
|---|---|---|
| `FACTORY_STARTER_MODEL` | `sonnet` | `--model` |
| `FACTORY_STARTER_EFFORT` | `high` | `--effort` |
| `FACTORY_STARTER_FALLBACK_MODEL` | `claude-sonnet-5-6` | `--fallback-model` (used when the main model is busy) |

An empty value leaves the flag out. `service install` writes these three into the plist from the environment it runs in. One that is not set there keeps the value of the plist already installed; with no earlier value it is left out and the default applies. To change one: `FACTORY_STARTER_MODEL=claude-opus-5-6 ~/.agent-factory/plugin/current/bin/factory-project service install`. The plist names the installed version's folder, so run `service install` after every `factory-install` too; a restart alone runs the old version.

### A long-lived Claude token (owner step, once)

The owner's interactive Claude login expires (`claude auth status` shows `loginExpiresAt`); sessions started on it then stop. To avoid that:

1. Run `claude setup-token` in a terminal and sign in; it prints a long-lived token.
2. Store it: `security add-generic-password -U -s agent-factory-claude-token -a claude -w` and paste the token at the prompt (never into a file or chat).

At each launch the starter runs `security find-generic-password -s agent-factory-claude-token -w` and, if it finds a token, passes it to that session as `CLAUDE_CODE_OAUTH_TOKEN`. It never logs or writes the token. With no such item it behaves as before (the interactive login).

Check it is used: the starter's log (`logs/starter-service.log`) has `long-lived Claude token from the keychain` for each session started (or `no long-lived Claude token` if none is stored, or `could not read the keychain item` if the read failed). The proof that it works is a session that keeps running after `loginExpiresAt` in `claude auth status`.

## On the dashboard

The page at http://127.0.0.1:7419 has a **Projects** section, read on every refresh from the registry with the same parser as `factory-project` (`lib/projects.py`). For each registered project: its goal (the first paragraph under `## Goal` in `project.md`), how many deliverables of its `fence` are done, and one row per deliverable: status, holder, lease end (red with "lapsed" once past), what it waits on, and whether it is ready now (the same answer as `factory-project next`). A held deliverable also appears under **Waiting on you** with its question. `/api/state` carries the same data as `projects`. A folder that cannot be read shows one "unreadable" line. The page never writes.
