# How it works

One item (a GitHub issue) goes in. A merged pull request and a run record come out. The builder never decides it's done: a separate checker does, and only a script merges.

## One run

```mermaid
sequenceDiagram
  actor You
  participant Board as Board (GitHub issues)
  participant Run as site-run script
  participant Builder as Builder agent
  participant Checker as Checker agent
  participant Merge as site-merge script

  You->>Board: open issue #1
  You->>Run: site-run test 1
  Run->>Builder: item + site recipe
  Builder->>Board: pull request on its own branch
  Run->>Checker: item + pull request (fresh session)
  Checker-->>Run: PASS or SEND BACK, with reasons
  alt PASS
    Run->>Merge: merge
    Merge->>Board: merged, issue closed
  else SEND BACK
    Run->>Builder: reasons, try again (at most 2 times)
  end
  Run-->>You: run record
```

## The states of a run

```mermaid
stateDiagram-v2
  [*] --> Idle: issue opened
  Idle --> Running: site-run
  state Running {
    Plan --> Build
    Build --> Check
    Check --> Build: send back
  }
  Running --> Merge: checker passes
  Merge --> Complete: merged
  Running --> Held: stuck, or sent back 3 times
  Merge --> Held: checks failing
  Held --> Running: a person clears it
  Complete --> [*]
```

| State | Means | Who moves it on |
| --- | --- | --- |
| Idle | The issue is on the board, no run yet | You, with `site-run` |
| Running: Plan | The builder reads the item and site recipe and writes the checks the work must pass | Builder |
| Running: Build | The builder makes the change on its own branch and opens a pull request | Builder |
| Running: Check | A fresh checker judges the pull request against the checks | Checker |
| Merge | `site-merge` merges only if the checker passed and GitHub's checks are green | Script |
| Complete | Merged, issue closed | Nobody: it's done |
| Held | Stuck. The run record says why | You |

## The parts

| Part | Where | Does | Never does |
| --- | --- | --- | --- |
| `site-run` | `bin/` | Moves a run through its states and writes the run record | Change code |
| Builder agent | `agents/builder.md` | Plans, builds, opens the pull request | Merge, or judge its own work |
| Checker agent | `agents/checker.md` | Reads the pull request and gives PASS or SEND BACK | Edit anything |
| `site-merge` | `bin/` | Merges after a PASS and green checks | Merge anything else |
| Work-item skill | `skills/work-item/SKILL.md` | The steps every builder follows, in every site | Change per site (sites add to it in their recipe) |

## The wall around a site

```mermaid
flowchart LR
  subgraph test["Site: test"]
    cfg["Own Claude config folder<br/>own login, settings, history"]
    tok["Own GitHub token<br/>opens only its repo"]
    deny["Deny rules<br/>Claude's file tools can't open other sites"]
    sb["Sandbox<br/>shell commands can't open other sites"]
    msg["No messaging<br/>other Claude sessions"]
  end
  test -. "can't see" .-x other["Any other site"]
```

The wall stops mistakes. It doesn't stop an agent deliberately looking for a gap: a site that needs that can run as its own Mac user (not built yet).

## Known gaps

| Gap | Why it matters | For now |
| --- | --- | --- |
| One GitHub token per site, shared by builder and checker | GitHub itself can't stop the builder approving its own pull request | `site-merge` is the only thing that merges, and it reads the checker's verdict from the run record |
| No separate Mac user per site | A hostile agent could look for a gap in the wall | Fine for a test site |
