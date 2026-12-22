# Agent Factory

[![tests](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain)

Agent Factory is a fixed process that moves clear tickets from left to right and uses Claude for parts of the work.

A ticket is a written request for one change to a GitHub repository, with a way to check the result. The factory's own program, not Claude, takes every ticket through the steps in the picture and decides when the ticket moves on. Claude does the parts that need judgement: one session writes the change, another checks it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/left-to-right-dark.svg">
  <img src="docs/images/left-to-right-light.svg" width="640" alt="Read from left to right. Optional first part: a person's idea is scored and shaped into a ticket by Claude. Every ticket then meets the Ready gate, where the program lets only complete tickets through. The factory: Ready, Build by Claude, Check by Claude, Tests on GitHub, Merge by the program, Done. A failure or a conflict goes back to Build. A stuck ticket waits in Blocked and says what it needs from a person.">
</picture>

Tickets written by hand enter at the Ready gate too.

**Use it when** the changes a project needs can be written down clearly, and tests can show whether they work. Code has to be Python with [uv](https://docs.astral.sh/uv/), or need no packages.

## One ticket's journey

1. **Idea:** an example note, written by Claude, reported a fault in [linkcheck](https://github.com/eoin-james-factory-lab/linkcheck), a tool that lists a file's links.
2. **Score, Shape, Ready gate:** Claude scored the idea and rewrote it as a ticket. The program let it in.
3. **Build:** a Claude session wrote the fix and its tests; the program opened [pull request 13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13).
4. **Check:** a second Claude session compared the change with the ticket and passed it.
5. **Tests, Merge, Done:** linkcheck's tests passed, so the program merged the change, 42 minutes after the note.

[The same ticket in detail, and what happens when a step fails](docs/how-a-ticket-moves.md)

## Who merges

- **The program merges by itself** when the change has passed Claude's check and the repository's own required checks, such as tests.
- **A person must merge** when the repository has no GitHub Actions or no required checks, when the settings say so, or when the change touches protected files: `.github/` and, by default, the top-level `CLAUDE.md`, `AGENTS.md` and `factory/`.

## Try it

On a Mac with Python 3.12 or newer and Xcode's command line tools:

```sh
git clone https://github.com/eoin-james-factory-lab/agent-factory.git
cd agent-factory
tests/run-all.sh --noclaude v1_research
```

This test takes a ticket that asks for a report through the factory's real steps to Done. Small programs stand in for GitHub and Claude, so it needs no login. `FAIL  0` in the output is good: it means no failures.

For real work, [set it up on a GitHub organization](docs/try-it.md). That needs a Mac that stays on, and it uses the allowance of a Claude login.

## What is not proven yet

Version 1 is not released yet; the tag `v1.0.0` belongs to an [earlier prototype](https://github.com/eoin-james-factory-lab/agent-factory/blob/33bdbeaa02f90b98f10f2fb327d83922ab866008/README.md). The factory has merged 11 pull requests, all in linkcheck, from test tickets and notes that Claude wrote. The Check step has since been replaced by one that also runs the code. Not yet done on GitHub, among other things: a ticket through that new step, a ticket sent back to Build, and an installation on a new organization. [Evidence and limits](docs/evidence.md)

## Read more

[Installer reference](docs/v1/install.md) · [How the code is built](docs/v1/pipeline.md) · [What is measured](docs/v1/telemetry.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)

Most other pages in `docs/` describe the prototype.
