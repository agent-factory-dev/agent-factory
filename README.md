# Agent Factory

[![tests](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain)

Agent Factory is a fixed process that moves clear tickets from left to right and uses Claude for parts of them.

A ticket asks for one change to a GitHub repository and says how to check the result. An ordinary program takes every ticket through the same steps and decides when it moves on. Claude does the parts that need judgement: one session writes the change, and another checks it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/left-to-right-dark.svg">
  <img src="docs/images/left-to-right-light.svg" width="640" alt="Read from left to right. Optional first part: a person's idea is scored and shaped into a ticket by Claude. Every ticket then meets the Ready gate, where the program lets only complete tickets through. The factory: Ready, Build by Claude, Check by Claude, Tests on GitHub, Merge by the program, Done. A failure or a conflict goes back to Build. A stuck ticket waits in Blocked and a person is told what it needs.">
</picture>

**Use it when** the changes a project needs can be written down clearly, and the project has tests that show whether a change works.

## One ticket's journey

1. **Idea:** a note said that [linkcheck](https://github.com/eoin-james-factory-lab/linkcheck), a small test project, missed some links.
2. **Ready:** Claude rewrote the note as a ticket, and the program found it complete.
3. **Build:** a Claude session wrote the fix and its tests; the program opened [pull request 13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13).
4. **Check:** a second Claude session compared the change with the ticket and passed it.
5. **Done:** the project's tests were green, so the program merged the change, 42 minutes after the note.

[The same ticket in detail, and what happens when a step fails](docs/how-a-ticket-moves.md)

## Who merges

- **The program merges by itself** when the check has passed and the tests that the ticket's repository requires are green.
- **A person must merge** when that repository requires no tests, or when the change touches protected files: `.github/`, and by default `CLAUDE.md`, `AGENTS.md` and `factory/`.

## Try it

On a Mac with Python 3.12 or newer and Xcode's command line tools:

```sh
git clone https://github.com/eoin-james-factory-lab/agent-factory.git
cd agent-factory
tests/run-all.sh --noclaude v1_ticket
```

This takes one ticket from a text file to Done, with small programs standing in for GitHub and Claude. It needs no login and changes nothing on GitHub. The word `FAIL` in the output is a count: `FAIL  0` means that it worked.

For real work, [set it up on a GitHub organization](docs/try-it.md).

## What is not proven yet

Version 1 is not released; the tag `v1.0.0` is an [earlier prototype](https://github.com/eoin-james-factory-lab/agent-factory/blob/33bdbeaa02f90b98f10f2fb327d83922ab866008/README.md). The factory has merged 11 pull requests, all in linkcheck and all from test tickets that Claude wrote. No live ticket has yet been sent back and repaired, and the installer has not been used on a new organization. [Evidence and limits](docs/evidence.md)

## Read more

- [Install guide](docs/v1/install.md)
- [How the steps connect](docs/v1/pipeline.md), for changing the code
- [What is measured](docs/v1/telemetry.md)
- [Changelog](CHANGELOG.md)

Most other pages in `docs/` describe the prototype.

MIT license: [LICENSE](LICENSE).
