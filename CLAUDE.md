# Agent Factory

A Claude Code plugin that runs work items in walled areas, each with its own login, board and alerts. Released: v0.1.0. Goal now: prove it on a real repo.

## Roles
Role names, not session names (sessions: `docs/working-rules.md`).
- Funnel: the only role that writes `design/decisions/`, with Eoin. Idea roles hand it proposals.
- Worker: builds, tests, merges and releases from `decisions/` and `items/` only; keeps `design/STATE.md`.
- Idea: each on its own branch `ideas/<topic>` in its own worktree, writing only `design/proposals/<topic>.md`.
- Watcher: reads every session, flags overlap and drift. Never instructs.

## Asking Eoin
Make your own calls and tell Eoin in one line. Ask only for big things: changing a firm rule or the roles, crossing GitHub accounts, spending money, deleting or making something newly public, or anything hard to undo. Questions go in one batched Discord ask.

## Names
Never a bare "account". Say the full name: GitHub account, AWS account, Discord server, Claude login.

## Read first
- `design/STATE.md` on the `design` branch (worktree `.claude/worktrees/design`): now only, under 50 lines.
- `design/README.md` there: what the design record holds, and how status reaches Eoin (Discord).
- `docs/how-it-works.md`, `docs/structure.md`, `docs/glossary.md`: the factory itself.

## Run
- Test: `tests/run-all.sh --noclaude -j 3` (macOS only; runs outside Claude's sandbox).
- Lint: `uvx ruff@0.17.8 check .` and `format --check`, plus the Python scripts in `bin/`.

## Rules
- The repo is public: push only `main` and tags, after `design/tools/release-scan.py` shows 0 findings. The design branch is backed up to a private repo, never pushed here.
- A process change updates its doc in the same commit.
- Firm rules: no item caps, Claude Code only, the factory never files its own work (`design/decisions/2026-12-18-goals-and-order.md` on the `design` branch).
- Never print or read secrets (webhooks, bot tokens).

## Done means
- CI green on the PR; touched tests rerun by the worker; Claude squash-merges its own PR and deletes the branch.
