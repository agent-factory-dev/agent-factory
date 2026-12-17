# How it works

An animated version of this page is in [explainer/](explainer/) (open `index.html` through `python3 -m http.server`). It is built from `core/ontology.yaml`; after changing the ontology rebuild it with `python3 -I docs/explainer/build.py`.
One item (a markdown file) goes in. A merge into the site's main, or a branch in your own repo, plus a run record come out. The builder never decides it's done: a separate checker does, and only the `site-run` script finishes.

## One run

```mermaid
sequenceDiagram
  actor You
  participant Run as site-run script
  participant Builder as Builder agent
  participant Checker as Checker agent
  participant Repo as Trusted repo

  You->>Run: item file in inbox/, then site-run test
  Run->>Run: recipe-check and static wall rows
  Run->>Builder: item check, then the item + recipe (in a throwaway clone)
  Builder-->>Run: its commits, as a bundle file
  Run->>Repo: fetch them as refs/factory/item
  Run->>Checker: item + diff + the kind's Checks (fresh session)
  Checker-->>Run: PASS or SEND BACK, with reasons
  alt PASS
    Run->>Run: keeps-working commands, approval level, budget
    Run->>Repo: local merge, or export as branch factory/item
  else SEND BACK
    Run->>Builder: reasons, try again (at most send_backs times)
  end
  Run-->>You: run record (.md for you, .json for the factory)
```

Terms: a **throwaway clone** is a fresh copy of the repo the builder works in, deleted after. The **trusted repo** is the site's own bare copy (no working files) that only the factory writes to. A **bundle** is one file holding a set of git commits.

## Stages

An item's stage is the stage of its newest event. The full list, with held reasons, is in [events](events.md) (checked against `core/ontology.yaml` by a test).

```mermaid
flowchart LR
  queued --> checking-item --> building --> checking-work --> done
  checking-work -- "SEND BACK" --> sent-back --> building
  checking-item -- "questions" --> held
  checking-work -- "limit, approval, budget, stuck" --> held
  held -- "a person clears it" --> queued
```

## Finishing

| The site has | PASS leads to | Level | A person must |
| --- | --- | --- | --- |
| no `source:` | A local no-ff merge into the site's own main (compare-and-swap, in the bare repo) | `merge` amber: done, and told to the person in the record | nothing |
| `source:` (your own repo) | Held `needs-approval`; after approval, branch `factory/<item>` appears in your repo | `export` red | run `site-approve <area> <item>`, then `site-run <area> <item>`; you merge the branch yourself (see the note below) |

Export only adds branch `factory/<item>` to your repo: no push, and your main and working files are untouched. Read the branch before you merge it. If your repo runs hooks from its own files (husky, for example), merging runs code the builder wrote.

A recipe may raise a level (a green/amber/red action) but never lower the core's. Red holds the item until `site-approve`; the approval file names the exact commit the checker passed, and is refused if that commit moved.

## The guards

| Guard | What it does |
| --- | --- |
| Ref guard | `site-run` records every git ref before the builder runs and holds the item `stuck` if anything but its own branch changed |
| Budget | `budget: items_per_day` in the recipe. Used up: a new item is held `over-budget` before any Claude call |
| Keeps-working | `keeps_working:` commands run after every builder turn, in a fresh checkout, inside a sandbox, no network. Any failure is a SEND BACK |
| Send-backs | At most `send_backs` (1 to 4, default 2). Then held `sent-back-limit` |
| Agent text is data | Anything an agent writes is never state. The factory keeps state in a JSON file beside each run record; every decision reads that |
| One parser per file | `site.yaml`, `recipe.md`, items and the JSON files each have one reader in `lib/`; no script reads the raw text for a decision |

## The wall around a site

```mermaid
flowchart LR
  subgraph test["Area: test, state in test/.factory"]
    cfg["Own Claude config folder<br/>login, settings, history"]
    clone["Work in a throwaway clone<br/>trusted repo never writable"]
    sb["Sandbox on every git command<br/>and keeps-working run"]
    env["Allowlisted env<br/>no tokens or keys"]
    deny["Path-scoped tools<br/>reads outside the work folder blocked"]
  end
  test -. "can't see" .-x other["Any other site, or your ~/.claude"]
```

The wall needs no list of areas: a session's sandbox denies every root an area can be under (`/Users`,
`/Volumes`, `/private`, `/opt`, `/home`, `/srv`, `/mnt`) and re-opens only its own area's `work/` and `shell/`, the
installed plugin, the Bash tool's scratch folder and the system folders tools read. A sibling area, an outer area
holding this one, and the area's own login, alert hook and trusted repo stay unreadable. A session writes only to
`work/`, `shell/tmp` (its temp folder) and the scratch folder: `shell/` is the area's zsh folder (ZDOTDIR), and its
`.zshrc` and `.zshenv` are read-only files written by `site-new`, so a builder cannot plant a start file that runs in
the checker's session. The per-user temp folder is not re-opened (it is shared by every area). The Bash tool's
scratch folder `/private/tmp/claude-<uid>` is re-opened to every area, so `site-new` and `site-run` refuse an area
inside it (tests put their areas elsewhere), and an area outside the denied roots.

`site-check-wall <area>` tests it; each row says `blocked` or `OPEN`. The wall stops mistakes and was proven against a real builder that tried to get round it ([proof](proof-milestone-1.md)). A site that needs more can run as its own Mac user (not built).

## The parts

| Part | Where | Does | Never does |
| --- | --- | --- | --- |
| `site-run` | `bin/` | Moves a run along, finishes it, writes the record | Change code |
| Builder agent | `agents/builder.md` | Builds and commits in the clone | Merge, push, or judge its own work |
| Checker agent | `agents/checker.md` | Reads the item and the diff, says PASS or SEND BACK | Edit anything |
| Work-item skill | `skills/work-item/SKILL.md` | The steps every builder follows | Change per site |
| Core | `core/ontology.yaml` | Words, stages, held reasons, levels, actions, floors | Get loosened by a recipe |

## Phone notifications (`factory-notify`, lib/notify.py)
`factory-notify setup` writes `~/.agent-factory/notify.json` (mode 600, a random topic) and never overwrites it; subscribe to the topic in the ntfy app. `factory-notify test` sends one generic message. `site-run` sends one message, once per item and state, when an item is held, held `needs-approval`, merged at amber, or stopped by a time limit: `<site>: <item> <state> (<reason>). Next: <command>`. Fixed fields only, never a title or agent text. A push that fails never fails or delays a run; a wrong `notify.json` is reported on stderr. Sessions cannot read `notify.json` (the factory home is in denyRead) or reach ntfy.sh; `site-check-wall` has a row for each.

The config is the area's own `<area>/.factory/notify.json` (item 27a): no fallback in the plugin or the factory home. With none, `site-run` writes the alert to `<area>/.factory/notify.log` and warns.
