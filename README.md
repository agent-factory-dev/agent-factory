# Agent Factory

[![tests](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain)

Agent Factory is a fixed process that moves clear tickets from left to right and uses Claude for parts of the work.

A ticket is a written request for one change to a GitHub repository, with a way to check the result. The factory's own program, not Claude, takes every ticket through the steps in the picture and decides when the ticket moves on. Claude does the parts that need judgement: one session writes the change, another runs it and checks it.

[One ticket in detail](docs/how-a-ticket-moves.md) · [Folder map and the program's six parts](docs/README.md) · [Set it up](docs/try-it.md) · [Evidence and limits](docs/evidence.md)

**Use it when** the changes a project needs can be written down clearly, and tests can show whether they work. The factory can install packages only for Python projects managed with [uv](https://docs.astral.sh/uv/). Other projects work only if their tests need nothing installed.

## Diagram

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/left-to-right-dark.svg">
  <img src="docs/images/left-to-right-light.svg" width="640" alt="Optional first part: a person's idea is scored and shaped into a ticket by Claude. The factory starts at the Ready gate, where the program lets only complete tickets through. Then: Ready, Build by Claude, Check by a second Claude session that runs the code, tests on GitHub, Merge by the program, Done. A failed check or test, or a clash with newer code, goes back to Build. A stuck ticket waits in Blocked.">
</picture>

The factory **begins at the Ready gate**, which tickets written by hand pass too. It **ends at Done**: the change is merged into the main branch of the ticket's repository and the ticket is closed. It does not release or deploy.

## One ticket's journey

A ticket from a trial run on the test project, [linkcheck](https://github.com/eoin-james-factory-lab/linkcheck), a small public tool that lists a file's links:

1. **Idea:** an idea written by Claude to test the factory said that `linkcheck big.md | head -1` ends in an error.
2. **Ready gate:** Claude rewrote it as a ticket whose "Done when" lines can be checked, and the program let it in.
3. **Build:** a Claude session wrote the fix, and the program opened [pull request 15](https://github.com/eoin-james-factory-lab/linkcheck/pull/15), which contains the ticket.
4. **Check:** a second session ran the code, found a case that lost output and sent it back. The builder [fixed it](https://github.com/eoin-james-factory-lab/linkcheck/pull/15/commits/415d1f0d0dcb8a313f67872f81d1425b9175fce2), and the second check passed.
5. **Done:** [the tests](https://github.com/eoin-james-factory-lab/linkcheck/actions/runs/51203952862) passed and the program merged the change, 30 minutes after the factory took the ticket for building (the trial's median was 19; both times are from the private event log).

## The board

Tickets live on one GitHub project board, and each column is a state of a ticket. The Ready gate is a check, not a column. The board of the trial is private.

| Column | The ticket |
| --- | --- |
| Ready | has passed the gate and waits its turn |
| Taken, Building | is being built by Claude |
| Checking | is being checked by a second Claude session |
| Sent back | returns to the builder with reasons |
| CI, Merging | waits for the tests on GitHub, then the program merges |
| Your merge | waits for a person to merge |
| Blocked | waits for access or a decision, or has failed more often than the settings allow |
| Done | is merged and closed |

Ideas have their own view of the board, where they wait to become tickets. The program moves the cards. A person can make a few moves, such as unblocking a ticket; any other move is put back with a comment.

## Who merges

- **The program merges by itself** when the change has passed the Check step and the tests that the repository requires on GitHub Actions.
- **A person must merge** when the repository requires no tests, when the factory's settings keep its merges for a person, or when the change touches protected files: `.github/` and, by default, the top-level `CLAUDE.md`, `AGENTS.md` and `factory/`.
- A **private repository on GitHub's free plan** cannot require tests, so there a person always merges.

## Install

First, try it without installing anything. On a Mac with Python 3.12 or newer and Xcode's command line tools, this needs no login:

```sh
git clone https://github.com/eoin-james-factory-lab/agent-factory.git
cd agent-factory
tests/run-all.sh --noclaude v1_research
```

This runs a test that takes a research ticket (a question to answer in a report) through the factory's steps to Done, with small programs standing in for GitHub and Claude; `--noclaude` means that no Claude is used. The output is one `PASS` line and a total; `FAIL  0` means that nothing failed.

To install it for real work, [set it up on a GitHub organization and file a first ticket](docs/try-it.md). That needs a Mac that stays on, and it uses the allowance of a Claude login.

## Proof

In the trial, on 22 and 23 December 2026, 20 test ideas were filed and 17 became merged code: linkcheck pull requests [15](https://github.com/eoin-james-factory-lab/linkcheck/pull/15) to [31](https://github.com/eoin-james-factory-lab/linkcheck/pull/31). The other 3 ideas scored too low to be taken up. The checker sent 5 of the 17 back once, and one of the 17 needed a decision from a person. [Numbers, limits and how to check the main claims](docs/evidence.md)

## Not proven yet

Version 1 is not released; the tag `v1.0.0` belongs to an [earlier prototype](archive/README.md), which nothing here uses. `v1` in a folder or file name means this new version. The trial used one test project and ideas that Claude drafted. The factory has not yet been installed on a new organization, and it has run only one ticket at a time.

## Read more

[Install reference](docs/install.md) · [Removing it](docs/uninstall.md) · [The steps in the code](docs/pipeline.md) · [What is measured](docs/telemetry.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
