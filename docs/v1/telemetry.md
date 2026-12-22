# Telemetry: what the factory measures

Every metric comes from the event log on this machine (`$AGENT_FACTORY_HOME/events/v1.jsonl`), so all three readers count the same way and none needs GitHub to do it.

| Reader | Shows |
|---|---|
| The dashboard (`bin/factory-dashboard`) | the items being worked now, and the last 7 days |
| `factory summary --week` | the last 7 days, as text |
| `RESULTS.md` in the config's `results_repo` | one section per reporting week (see below), newest first |

| Metric | How it is counted |
|---|---|
| Time in state | how often a state was left in the period, with the median and longest stay. An undone human move does not count as leaving |
| Rounds | moves to Sent back, and the round over the limit that goes to Blocked. Per job type: those in the period. Per done ticket: all it ever had |
| Merge rate | Done out of Done and Dropped, for tickets a worker had claimed. A split parent is never claimed, so it does not count |
| Tokens, cost, session time | per job type, in the period they were reported. Session time is the time in Building and Checking; Shaping is left out because items also queue there. Cost is 0 on a Claude subscription |
| Usage limit | how often the Claude login reached it |
| Stuck | stays in a working state (those of the board's Stuck view) longer than `stuck_seconds` |

`lib/v1/reports/telemetry.py` does the counting. A Status change does not say everything, so `lib/v1/reports/stages/weekly.py` adds events of its own: `job-type` when a ticket is shaped or claimed, `merged-pr` when it is done, `stuck` once per stay, and `results-checked` (with its tokens) for each checker session on the weekly page. A stuck item is reported, not moved; moving it is the job of the timers.

## The weekly page

After `digest_weekday` at `digest_time` the stage reports the 7 days before that moment. It makes the branch `factory/results-<date>` in `results_repo` and opens a PR that adds the week to `RESULTS.md`.

- **Merging.** As for a ticket's PR, code merges it when the repo's readiness level is 1, its checks are green and a checker session gives PASS. `RESULTS.md` must not be a protected path, and the PR may change nothing else. Otherwise a person merges it. Readiness is measured for `enabled_repos` only, so a results repo outside that list always waits for a person.
- **Closing the PR** without merging it skips that week.
- **No PR is opened** for a week in which no item moved, or while an earlier results PR is open. A week that waits longer than 7 days for that is left out.
- **Missing facts.** When GitHub does not give a ticket's PR, the page waits up to a day for it, then goes out without it.
- **The page may be public.** It holds totals, and the titles and links of PRs in `results_repo`. It names no item of the work repo and no PR of another repo.

`stuck_seconds` and `results_repo` may be null: then nothing is reported as stuck, or no page is written.

Tests: `tests/run-all.sh --noclaude v1_telemetry` and `tests/run-all.sh --noclaude 01`.
