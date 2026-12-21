# Agent Factory

A Claude Code plugin that runs work items in walled areas, each with its own login, board and alerts. Released: v0.1.0. Goal now: prove it on a real repo.

## Where work lives
Projects are files on the `design` branch (worktree `.claude/worktrees/design`): `design/projects/<project>/HOW-TO-PICK-UP.md` says how any session picks up a deliverable; `project.md` there is the plan. Status is on the dashboard (http://127.0.0.1:7419). The rules that stay: `design/gospel/standards.md`. Any other old rule: `design/archive/rules-unquoted-2026-12-19.md`.

## Names
Never a bare "account". Say the full name: GitHub account, AWS account, Discord server, Claude login.

## Read first
- `docs/how-it-works.md`, `docs/structure.md`, `docs/glossary.md`: the factory itself.

## Run
- Test: `tests/run-all.sh --noclaude -j 3` (macOS only; runs outside Claude's sandbox). Builders run their touched tests freely: `tests/run-all.sh --noclaude <pattern>`.
- A builder or suite silent for over an hour gets checked for real (what is running, what is stuck), not waited on.
- uv: 0.10.7 on the Mac and in CI (`.github/workflows/tests.yml` pins it; change both together). CI runs 5 shards (`tests/run-all.sh --shard I/5`).
- Lint: `uvx ruff@0.17.8 check .` and `format --check`, plus the Python scripts in `bin/`.

## Rules (sources in `design/gospel/standards.md`)
- Repository text (docs, code comments, commits, issues and PRs) is neutral, formal and factual, for a reader with no prior context. State the reason for a decision, not who asked for it. No first person, quoted conversations, personal details or progress narration.
- Make your own calls; ask only for big things. Ask before spending money, crossing GitHub accounts, or anything paid.
- The repo is public: a branch is pushed only through `bash design/tools/scan-gate.sh <repo> <branch>` (0 findings). The `design` branch is backed up to a private repo, never pushed here.
- No item caps. Claude Code only. The factory never files its own work.
- Never print or read secrets (webhooks, bot tokens).
- Archive, never delete.

## Done means
- CI green on the PR; touched tests rerun; Claude squash-merges its own PR and deletes the merged PR branch (restorable on GitHub).
