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
| `done <folder> <Dnn> <who>` | to `done`; refused while a box is unticked or Proof is empty |
| `check <folder>` | exit 0 when well formed; exit 1 with the problems: a missing `needs:` id, a cycle, an unknown status, no "Done when" or "Proof" |
| `add <folder>` | writes the folder's absolute path into the registry |

Ready now means: `open`, or `claimed` with a lease that has ended; every id in `needs` is `done`; and no live claim's `touches` overlaps. A `held` deliverable is taken again only after a Log line containing `owner:` follows its `hold:` line.

## One change, one commit, one event

Each change edits one file, adds one Log line, makes one commit of that file only (`git commit -- <file>`, so other staged work is never swept in) and writes one event (area from `project.md`, item `<project>-<Dnn>`: open is `queued`, claimed `building`, held `held` with reason `stuck`, done `done`). A `mkdir` lock at the repository root makes two changes at once safe on one Mac: of ten parallel `take` calls on one id, one wins.

If git cannot write inside Claude's sandbox (`.git/worktrees` is read-only there), the error says so: rerun that one command with the sandbox off.

## Lease

3 hours. A claim that is not renewed lapses and the next `take` gets it; the Log records whose lease ended.

## Registry

`$AGENT_FACTORY_HOME/projects.json` (default `~/.agent-factory/projects.json`, mode 600) holds only `{"projects": ["<absolute folder>", ...]}`. The dashboard and the session starter read it, so no project path is in the code.
