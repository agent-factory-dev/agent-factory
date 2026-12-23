# Agent Factory

A program that moves tickets from Ready to merged code and starts Claude sessions for the parts that need judgement: `bin/factory`, code in the six folders `ideas/`, `delivery/`, `control/`, `reports/`, `setup/` and `github/`. It works in the repos of one GitHub organization, from a Mac. Goal now: release v1.0.0.

## Where work lives
Projects are files on the `design` branch (worktree `.claude/worktrees/design`): `design/projects/<project>/HOW-TO-PICK-UP.md` says how any session picks up a deliverable; `project.md` there is the plan. Status is on the dashboard (http://127.0.0.1:7419). The rules that stay: `design/gospel/standards.md`. Any other old rule: `design/archive/rules-unquoted-2026-12-19.md`.

## Names
Never a bare "account". Say the full name: GitHub account, AWS account, Discord server, Claude login. The names of states, moves, fields and ticket types come from `core/ontology-v1/`.

## Read first
- `docs/README.md`: the folders of the code, the loop and its commands. `docs/pipeline.md`: the steps of a ticket. `docs/install.md`: setting it up.
- `docs/projects.md`: the project tool and the session starter (`factory-project`), which build this repository. They are not part of the loop.
- `archive/` is the prototype. Nothing in it is used: don't read it for how things work, and don't change it.

## Run
- Test: CI runs the whole suite. Locally, run the touched tests: `tests/run-all.sh --noclaude <pattern>` (outside Claude's sandbox). What runs where: `docs/ci.md`.
- A builder or suite silent for over an hour gets checked for real (what is running, what is stuck), not waited on.
- uv: 0.10.7 on the Mac and in CI (`.github/workflows/tests.yml` pins it; change both together). CI runs 5 shards (`tests/run-all.sh --shard I/5`).
- Lint: `uvx ruff@0.17.8 check .` and `format --check`, plus the Python scripts in `bin/`; `python3 tools/lint_hardcoded.py`: values belong in the site config, not in the code.
- The loop and the starter each run from an installed copy, never from a checkout: a change here reaches them only through `factory service install` and `factory-install`.

## Rules (sources in `design/gospel/standards.md`)
- Repository text (docs, code comments, commits, issues and PRs) is neutral, formal and factual, for a reader with no prior context. State the reason for a decision, not who asked for it. No first person, quoted conversations, personal details or progress narration.
- Make your own calls; ask only for big things. Ask before spending money, crossing GitHub accounts, or anything paid.
- The repo is public: a branch is pushed only through `bash design/tools/scan-gate.sh <repo> <branch>` (0 findings). The `design` branch is backed up to a private repo, never pushed here.
- Agents may file Ideas, never Ready tickets: only shaping makes one, from a triaged Idea.
- No item caps. Claude Code only.
- Never print or read secrets (webhooks, bot tokens).
- Archive, never delete.

## Done means
- CI green on the PR; touched tests rerun; Claude squash-merges its own PR and deletes the merged PR branch (restorable on GitHub).
