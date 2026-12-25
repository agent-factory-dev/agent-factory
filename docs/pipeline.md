# The v1 pipeline: how the stages connect

A stage is one module in the `stages/` folder of `ideas/`, `delivery/`, `control/` or `reports/`. The loop calls it; it reads GitHub, does one step, writes GitHub, and returns. Stages never call each other: what one leaves on the issue is what the next one reads.

| Part | File |
|---|---|
| How a stage is called, hook order, one tick | `control/pipeline.py` |
| `ctx`, data shapes, shared moves | `control/contracts.py` |
| Claude sessions: start, poll, stop | `delivery/runner.py` |
| Stub runner, an item in any state, samples | `tests/factory/stubs.py` |

## One tick

```
finish cut-short endings -> on_tick hooks, in order -> read the board -> run(ctx, item) for each card -> on_event hooks, one call per new event
```

- The loop makes a new `Ctx` each tick and calls `pipeline.tick(ctx, found)`; before the first one, `pipeline.start(ctx, found)`. Both return a `Report` (`called`, `failed`). A call that raises does not stop the others. If the board could not be read, `failed` has an entry named `pipeline.BOARD`.
- **Nothing waits.** A build takes hours; a stage starts the session, returns, and asks again next tick.
- **Everything can be repeated.** The loop may be killed between any two lines. Write the data first and the Status last, and check whether a step is already done before doing it again.
- **Paused** (`paused: true` in the site config): only hooks of modules with `when_paused = True` run, so running sessions keep their lease and the bot can hear "start". No `run`. Time spent paused still counts towards the timers.
- **Time asleep does not count** towards a state's time limit, except Parked's, which is in calendar days. The first tick after a sleep writes an `asleep` event with its length, and `ctx.awake_since(start)` leaves that out. Waits (a lease, a back-off, a usage limit) go by the clock.
- **Refinement off** (`refinement: off`): triage and shaping do nothing, so Ideas stay where they are and nothing about them fails or alerts. The line from Ready to Done goes on; `factory ticket file` feeds it. A triage or shaping session that was running ends by itself and its answer waits.
- A card whose Status a human changed is given to no stage until `moves` has accepted or undone the change.

## Who owns which state

One module per state. "May set" is every Status that module's `run` (or, for Rethink, its hook) may move the item to. `tests/factory/test_contracts.py` checks this table against `core/ontology-v1/transitions.yaml`.

| State | Module | Reads | Writes | May set |
|---|---|---|---|---|
| Inbox | triage | the Idea, near items, triage-result | Impact, Confidence, Size, Value, scores note, Related line, claim (its session) | Merged, Shaping, Backlog, Parked |
| Backlog | triage | the scores | Value | Parked, Shaping |
| Parked | triage | the scores, time in state | Value | Backlog, Dropped |
| Shaping | shaping | the Idea, related items, shaper-result | body, issue type, Priority, Size, Target repo, blocked-by, children, split note, claim (its session) | Ready, Rethink |
| Rethink | rethink | a rethink drop-file from the owner's `/rethink` session (an `on_tick` hook; nothing happens until the owner acts) | body or issue closed, a comment with the why | Shaping, Dropped |
| Ready | claim | Priority, age, blocked-by (`holds` in `delivery/claim.py`), `workers`, `is_split_parent`, `limited_until` | Worker, assignee, claim | Taken |
| Taken | build | ticket, claim (branch) | claim.session | Building, Ready |
| Building | build | claim.session, builder-result, bundle | branch, PR, claim.pr, drop-file (follow-ups) | Checking, Blocked, Rethink |
| Sent back | build | `feedback(ctx, item)`, claim (branch) | claim.session | Building, Blocked |
| Checking | check | the PR's diff and text, ticket, checker-verdict | claim.session, checker-verdict note, send-back note, Rounds | CI, Sent back, Blocked |
| CI | ci | claim.pr, its checks, changed paths, `level(ctx, repo)`, checker-verdict | send-back note, Rounds, claim (session, counts) | Merging, Your merge, Checking, Sent back, Blocked |
| Merging | merge | claim.pr, its checks, changed paths, `level(ctx, repo)`, whether the ticket is still open, checker-verdict | rebase, squash-merge, issue closed, send-back note, Rounds, claim (session, counts) | Done, Your merge, Checking, Sent back, Blocked |
| Your merge | merge | claim.pr: did a human merge it, and does it hold a commit no checker passed? checker-verdict | issue closed, one comment per unchecked commit | Done |
| Blocked | timeouts | claim (`error`, `retry_at`, `counts`), Block reason | counts, Block reason cleared | Ready |

Done, Merged and Dropped are ends: no module owns them.

Triage never sends an agent's own Idea (Source agent-in-work or research-factory) past Backlog: a person moves it to Shaping. An Idea of the owner's (Source you) is never merged as a duplicate, only linked. Besides shaping, `factory ticket file` puts a hand-written ticket into Ready; both go through the Ready gate (`delivery/gate.py`).

## Hooks: work that belongs to no state

They run in this order: `pipeline.HOOK_ORDER` first, then the rest by name. `on_event` hooks run last, after the stages, so an alert goes out in the tick of the move.

| Module | Hook | Does | Moves |
|---|---|---|---|
| readiness | on_tick | measures each target repo on the first tick after a start and once a day | |
| moves | on_tick (when_paused) | finishes a Status move of the factory that a kill cut short; not while paused: accepts or undoes human moves; mirrors a human close (from Ready on for any reason, before that only as not planned), after stopping the item's session and ending its claim. A closed ticket whose PR is merged goes to Done instead; in CI, Merging and Your merge it is left to the stage, and so is a split parent whose children are all done | Inbox -> Dropped, Rethink -> Dropped |
| timeouts | on_tick | the timers of `timeouts.yaml`, but not the lease, Shaping or Parked; stops the session first. Over its limit but with a good result waiting (after a pause): left to its stage for one tick, noted in the claim's `counts`; the next tick it is blocked. **The 4 h Building budget is checked here, before lease expiry**. Before the timers: writes down how long the Mac slept, and asks Claude again while it is down (below) | Taken -> Ready, Building -> Blocked, Checking -> Blocked, Sent back -> Blocked, CI -> Blocked, Merging -> Blocked |
| claim | on_tick (when_paused) | heartbeat for each claim where `runner.beating` says so, then lease expiry (not while paused). A ticket whose build session died without a result is taken again at most `max_retakes` times in a row, then Blocked (keeps-failing) | Taken -> Ready, Building -> Ready, Building -> Blocked |
| merge | on_tick | closes a split parent when its children are done | Ready -> Done |
| shaping | on_tick | the Shaping timer; claims waiting Ideas | Shaping -> Rethink |
| bot | on_tick (when_paused) | keeps the bot's connection up, posts the message with the controls and the replies still owed. Presses are heard in its own thread; retry and drop wait for this hook and do what a person does on GitHub | Blocked -> Ready |
| dropfolder | on_tick | files `ideas` drop files as Dumps and Ideas | New -> Inbox |
| rethink | on_tick | applies `rethink` drop files | Rethink -> Shaping, Rethink -> Dropped |
| triage | on_tick | keeps the Value of waiting Shaping items right | |
| weekly | on_tick | the weekly results PR | |
| alerts | on_event, on_tick (when_paused) | one alert per event into Blocked or Rethink; one when Claude is down and one when it works again, and none for the items that waited for it; the daily digest | |

`on_event(ctx, event)` gets each event about an item once, in order. If it raises, it gets the same event again next tick, so return normally for an event you do not care about, such as one whose `what` is `contracts.REVERT` (an undone drag; the item never left its state). A new module starts at the end of the log.

## What a stage uses

| To | Call |
|---|---|
| name a state, reason, source, job type or timer | `STATE.SENT_BACK`, `REASON.KEEPS_FAILING`, `SOURCE.YOU`, `JOB.FIX`, `LIMIT.LEASE` (a quoted name fails the lint) |
| read an item | `ctx.fields(item)` (all fields); `issues.get(ctx.core, *ctx.issue(item))`; all cards: `ctx.board()` (project fields only, so no Priority) |
| move an item | `ctx.move(item, STATE.X, why, **result.usage)`: the only way; it passes other arguments on to `status.set_status`. After the Ready gate: `via="Gate"`, here and in `end`; Shaping to Ready is refused without it. Human moves: the other calls in `control/status.py` |
| write another field | `ctx.write_fields(item, {ROUNDS: 2})`; None clears it |
| record something that is not a move | `ctx.event(item, what, why)` |
| know how long it has been in its state | `ctx.now() - ctx.entered(item, state)`; for a time limit `ctx.awake_since(ctx.entered(item, state))`; limits: `timers(ctx, state)` |
| read or change the claim | `read_claim`, `update_claim(ctx, item, session=...)` |
| hold an item | `take_claim(ctx, item, step)`; None: not now. Also for triage and shaping sessions |
| send it back to the builder | `send_back(ctx, item, "checker", reasons)`: note, Status and Rounds, or Blocked when over `max_rounds` |
| block it | `block(ctx, item, REASON.X, why)`: claim ended, Block reason, Status |
| stop holding it (Done, Rethink, Ready, or staying where it is) | `end(ctx, item, how, STATE.X, why)`. The claim records the ending first, so a kill part-way is finished at the next tick |
| start something new (a claim, a session) | not while `limited_until(ctx)` gives a time: the Claude login is at its limit, or Claude is down |
| file an Idea | code: `filing.file_idea(ctx, idea, source, parent)` (`ideas/filing.py`); for a session's follow-ups: `drop(ctx.home, <the session's workdir name>, drop_file)` |
| know if code may merge | `level(ctx, repo) == 1`, and no protected path in the PR (`config.is_protected`) |

An Idea that is shaped keeps its issue but its name changes from `factory-site.idea.7` to `factory-site.ticket.7`. Compare items by `contracts.key(item)`.

## Sessions

```python
workdir = session_dir(ctx, claim["run_id"], "checker", rounds)
handle = session_of(claim, workdir)
if handle is None:
    handle = start_session(
        ctx,
        "checker",
        prompt,
        workdir,
        {
            "files": {"ticket.md": ticket, "diff.patch": diff, "pull-request.md": text},
            "repo": repo,
            "branch": claim["branch"],
            "commit": head,
            "base": base,
        },
    )
    update_claim(ctx, item, session=handle)
result = poll_session(ctx, handle)
if result is None:
    return  # still running
```

- One workdir is one session. Starting again in the same workdir returns the session already there, so a crash between the start and `update_claim` starts nothing twice. For a retry use another `n`: `f"{rounds}-1"`, and keep the number of retries in the claim's `counts`.
- A session never holds a token. It gets files and a clone; it gives back a result JSON and, for builder and researcher, a git bundle. `poll_session` has checked the JSON against the role's shape.
- The checker runs the change. It gets the builder's sandbox and an installed clone of the branch, writes only there and in a temp folder of its own, and all of it is thrown away. Only its result JSON is read, and it counts only while the PR is still at the commit the session was given (`result.commit`); else the check is run once more. Code reads that commit before the diff and passes it as `commit`: a session whose branch is on another one by then does not run, and counts as one that gave no usable verdict. The session runner writes `diff.patch` from that commit itself, against the branch the PR goes into (`base`); the diff the stage reads from the PR only shows that GitHub can show the change at all.
- Code writes the judged commit into the verdict it keeps. `ci` and `merge` act only while the PR holds that commit, or the same commits on a newer base with every file exactly as git's three-way merge makes it, as after a rebase (`_pr.unchecked`, `changes.same_change`). Anything else, or a verdict without a commit, goes back to Checking with the reason on the ticket; Rounds stay, and the claim's `counts` give the new session its own folder. A rebase that git cannot reproduce that way for one file (both sides added or removed it, or changed a binary one) is checked again. In Your merge the card does not move: the ticket gets one comment per unchecked commit, and a merge of the base into the branch counts as unchanged when every file still matches. A commit pushed and merged before the factory looked again is said too, after the merge.
- A checker's PASS counts only with a command and its result for each Done-when line, enough cases beyond the builder's tests (`checker-cases` of the job type), and the builder's claims compared with what happened (`_moved` and `_missed` in `delivery/stages/check.py`). After a FAIL the builder gets the reasons, each failed case (command, expected, actual) and each claim that does not hold.
- The checker gets the ticket's comments as `comments.md`, without the factory's own. Code marks each one: it counts when a person with write access to the ticket's repository wrote it, and the ticket's text was not changed after it (`_comments` in `delivery/stages/check.py`). An answer that counts wins over the Done-when line it answers.
- The builder's summary is the "What changed" part of the PR, which the checker tests. When a ticket was sent back, the new summary replaces it.
- A Research ticket goes through the same stages. The build stage starts a `researcher` for it instead of a `builder`, refuses a change to anything but the ticket's own `docs/research/<number>-<short-name>.md`, and files its follow-ups with Source research-factory (`delivery/stages/_research.py`).
- After a restart the handle in the claim comment is all the loop needs. There is no local state file.
- Shaping and triage sessions use a claim comment too, so they are found again the same way.

| `result.error` | Means | What the stage does |
|---|---|---|
| lost | the process is gone and left no result | Building: nothing; the heartbeat has stopped, the lease runs out and the item is taken again. Other states: start once more with a new `n`, then as for timeout |
| usage-limit | the Claude login is at its limit; `retry_at` when known | `block(..., REASON.OUTSIDE_DOWN, why, error=..., retry_at=...)`; cleared after the reset, and not counted as an auto-clear. Inbox and Shaping cannot be Blocked: `end(ctx, item, how, error=..., retry_at=...)` and stay (`blocks.yaml`, D51); `take_claim` waits until `retry_at`, or one lease |
| claude-down | Claude is down for every session: an outage, an API error or a dead login | `block` with outside-down; Inbox and Shaping: as for usage-limit. Cleared once Claude answers (below) |
| api-error | GitHub did not give the code of the target repo | `block` with outside-down; Inbox and Shaping: as for usage-limit |
| needs-login | GitHub refused the code of the target repo | `block` with needs-access; Inbox and Shaping: as for usage-limit |
| timeout | the runner ended it after `seconds` | `block` with keeps-failing; Shaping: Rethink |
| bad-result | no valid result JSON | one retry, then as for timeout; triage: stays in Inbox, with an event |

### While Claude is down

The first session that reports `claude-down` writes an event about the login, and from then on `limited_until` holds every new claim and session. The queue is not touched: only tickets whose session was running go to Blocked, and one in Sent back or Checking waits there.

One small session then asks Claude, with the model and the login of the session that failed (`ask_claude` in `control/blocks.py`):

- **It answers at once, and only one ticket has failed:** the failure may be the ticket's own. No alert; the ticket is cleared, which counts towards `max_auto_clears`, and tried again before any other.
- **It does not answer, or a second ticket fails before a session has worked:** the outage is confirmed and the owner is told once. Claude is asked every `outage_retry_seconds`, and each answer lets the tickets that failed try again, without a count.

The outage ends when a session of the role that failed has worked; the owner is told that once too. When nothing is left that would come to such a session (the item was dropped or can no longer be claimed, or its stage is switched off), it ends by itself, `outage_retry_seconds` after the answer or one lease if that is longer (`end_outage` in `control/blocks.py`); not while the factory is paused. A failure after that is a new outage with its own alert.

The event log is the only record: on a new machine the first session that fails starts it again.

## Data the stages leave

`contracts.validate(kind, data)` checks each JSON shape and returns a clean copy; `tests/factory/stubs.py` has a good and a bad sample of each (`GOOD`, `BAD`). `check_pr_body` and `level` check the last two rows; their samples are in `tests/factory/test_contracts.py`.

| Shape | From -> to | Where it is |
|---|---|---|
| claim | claim -> every factory stage | one comment per claim, edited while it lasts |
| builder-result | session -> build (also Research) | the session's result JSON |
| checker-verdict | session -> check | result JSON, then a comment on the issue |
| send-back | check, ci, merge -> build | a comment on the issue |
| split | shaping -> claim, merge | a comment on the parent: never claim it, close it when the children are done |
| shaper-result | session -> shaping | result JSON |
| triage-result | session -> triage | result JSON |
| scores | triage -> triage | a comment on an Idea: the scores code wrote and the duplicates merged into it |
| drop-file | a session (through `factory drop`) or build -> dropfolder, rethink | `$AGENT_FACTORY_HOME/drop/<name>.json` |
| PR body | build -> GitHub | `pr_body(...)`; `check_pr_body` returns the ticket it closes |
| `level(ctx, repo)` | readiness -> ci, merge | 0 or 1 |

A comment that carries data starts with `<!-- factory:<kind> {json} -->`, then one line for a person. Only the first line counts.

A comment counts only when the factory's own GitHub identity wrote it, also one without data that code finds by its mark (the text kept before shaping, a rethink verdict). Nothing is taken from the mark in anybody else's comment. The same holds for the text comments that say where a duplicate went, and for the mark of a drop file at the end of an issue's text, which counts only in an issue the factory opened. Code reads comments through `contracts.own_comments` and issues through `core.opened`; `core.own` in `github/core.py` says who the factory is: the bot user of the App in `app_id`, or the user of the machine user's token. `factory idea show` uses the owner's `gh` login and reads no token of the factory's, so it can tell an App's comments and no machine user's: on a machine-user site it shows the factory's records as ordinary comments, which hold the same words, and no `Last step`.

## Changing a contract

In its own small PR, with the reason in the Log of each open deliverable it affects.
