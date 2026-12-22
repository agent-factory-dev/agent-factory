# Agent Factory

[![tests](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain)

Agent Factory is a fixed process that moves clear tickets from left to right and uses Claude for parts of the work.

A ticket is a written request for one change to a GitHub repository, with a way to check the result. The factory's own program, not Claude, takes every ticket through the steps in the picture and decides when the ticket moves on. Claude does the parts that need judgement: one session writes the change, another checks it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/left-to-right-dark.svg">
  <img src="docs/images/left-to-right-light.svg" width="640" alt="Read from left to right. Optional first part: a person's idea is scored and shaped into a ticket by Claude. Every ticket then meets the Ready gate, where the program lets only complete tickets through. The factory: Ready, Build by Claude, Check by Claude, Tests on GitHub, Merge by the program, Done. A failure or a conflict goes back to Build. A stuck ticket waits in Blocked and a person is told what it needs.">
</picture>

A ticket is shaped from an idea or written by hand. Either way, it enters through the Ready gate, which refuses an incomplete one.

**Use it when** the changes a project needs can be written down clearly, and tests can show whether they work.

## One ticket's journey

1. **Idea:** a note, written by Claude as a test, reported a fault in [linkcheck](https://github.com/eoin-james-factory-lab/linkcheck), a small tool that lists the links in a file.
2. **Score, Shape, Ready gate:** Claude scored the idea and rewrote it as a ticket. The program let it in.
3. **Build:** a Claude session wrote the fix and its tests; the program opened [pull request 13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13).
4. **Check:** a second Claude session compared the change with the ticket and passed it.
5. **Tests, Merge, Done:** linkcheck's tests were green, so the program merged the change, 42 minutes after the note.

[The same ticket in detail, and what happens when a step fails](docs/how-a-ticket-moves.md)

## Who merges

- **The program merges by itself** when the change has passed the check and the repository's required tests.
- **A person must merge** when the repository has no required tests, or when the change touches protected files (`.github/`, `CLAUDE.md`, `AGENTS.md` and `factory/`; all but the first can be changed in the settings).

## Try it

On a Mac with Python 3.12 or newer and Xcode's command line tools:

```sh
git clone https://github.com/eoin-james-factory-lab/agent-factory.git
cd agent-factory
tests/run-all.sh --noclaude v1_ticket
```

In a few seconds, the test `v1_ticket` takes one ticket from a text file to Done, with small programs standing in for GitHub and Claude. It needs no login. The output contains the word `FAIL` even when all is well: `FAIL  0` means no failures.

For real work, [set it up on a GitHub organization](docs/try-it.md). That needs a Mac that stays on and a Claude login, whose allowance it uses.

## What is not proven yet

Version 1 is not released yet; the tag `v1.0.0` belongs to an [earlier prototype](https://github.com/eoin-james-factory-lab/agent-factory/blob/33bdbeaa02f90b98f10f2fb327d83922ab866008/README.md). The factory has merged 11 pull requests, all in linkcheck and all from test tickets or notes that Claude wrote. Not seen in real use yet: a ticket that goes back to Build and is repaired, and the installer on a new organization. [Evidence and limits](docs/evidence.md)

## Read more

[Installer reference](docs/v1/install.md) · [How the code is built](docs/v1/pipeline.md) · [What is measured](docs/v1/telemetry.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)

Most other pages in `docs/` describe the prototype.
