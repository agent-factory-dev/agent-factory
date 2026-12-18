# Agent Factory

A Claude Code plugin that runs work items in walled areas, each with its own login, board and alerts. Released: v0.1.0. Goal now: prove it on a real repo.

## Roles
- High seat: a separate session that proposes design ideas. Eoin agrees or not.
- Worker: builds, tests and releases what is agreed, and keeps `design/STATE.md`. Makes process and technical calls itself and says so in one line.
- Ask Eoin only for: PR merges, approving merges in areas, real product choices. Batch them in one message.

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
- Never print or read secrets (webhooks, bot tokens).

## Done means
- CI green on the PR; touched tests rerun by the worker; Eoin merges.
