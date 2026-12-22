# Agent Factory

Agent Factory takes small, clearly described coding tickets on GitHub and turns them into merged pull requests, using Claude, without a person at the keyboard. An ordinary program runs the process: it starts one Claude session to build each change and a second one to check it, and it merges only when the check and the repository's own tests pass.

> **Status:** version 1 is in development and not released. The tag `v1.0.0` in this repository names an earlier prototype with different commands ([its README](https://github.com/eoin-james-factory-lab/agent-factory/blob/33bdbeaa02f90b98f10f2fb327d83922ab866008/README.md)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/left-to-right-dark.svg">
  <img src="docs/images/left-to-right-light.svg" width="640" alt="Two rows, each read from left to right. First row, optional: a person's idea is scored and shaped by Claude, then a gate in code lets only a complete ticket through. Second row, the factory: Ready, Build by Claude, Check by Claude, Tests on GitHub, Merge by code, Done. A change that is not good enough goes back to Build, a few times at most. A stuck ticket waits in Blocked and a person is told what it needs.">
</picture>

**When it fits:** a GitHub organization has a list of small fixes, small features or questions to research, each result can be checked by a test or a command, and nobody has time to work through the list.

**See it work:** [the pull requests it opened and merged](https://github.com/eoin-james-factory-lab/linkcheck/pulls?q=is%3Apr+is%3Amerged+author%3Aapp%2Feoin-james-agent-factory) in linkcheck, a small public command-line tool used as its test project.

## One ticket, from note to merged code

This ticket went through on 22 December 2026 (times in UTC). Notes and tickets are kept in a private repository, so that side is quoted here. The pull request is public and contains the full ticket.

1. **Note, 12:46.** A rough note with three thoughts was handed in. It was written for this test, but the fault it describes is real. Two thoughts were kept as ideas; this is the start of the one about the fault:

   ```text
   linkcheck again. so i have [x](x.md "<!--") in a page, a title
   with a comment opener in it, and then [a](a.md) and a real comment
   further down. it lists NOTHING.
   ```

2. **Ticket, 12:55.** Claude scored the idea, then rewrote it as a ticket: the problem, a command that shows it, and four "Done when" lines that can each be checked. One of them:

   ```text
   The command under "How to reproduce" prints `-: x.md` and `-: a.md`
   ```

   The gate, which is code, found the ticket complete. It then waited 18 minutes while another ticket was worked on.

3. **Code change, 13:21.** A Claude session wrote the fix and its tests in a throwaway copy of the repository. Code opened [pull request 13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13).

4. **Verdict, 13:25.** A second Claude session, which had not seen the first one work, compared the change with the ticket:

   > PASS. All four Done-when lines are met [...] I ran nothing, so test and lint results rest on reading the code and on CI [...]

   At that time the checker could only read. It has since been changed to [run the code and try cases of its own](https://github.com/eoin-james-factory-lab/agent-factory/pull/111).

5. **Merge, 13:28.** [The repository's tests](https://github.com/eoin-james-factory-lab/linkcheck/actions/runs/51068001613) were green, so code merged the change ([the diff](https://github.com/eoin-james-factory-lab/linkcheck/pull/13/files)) and closed the ticket: 42 minutes after the note.

After the note was filed, no person touched the ticket, the pull request or the board.

## Where it begins and ends

**It begins at Ready.** A ticket enters the queue only through the Ready gate: code checks that every required section is there and that each "Done when" line says how it is verified.

**It ends at Done.** The change is merged into the main branch and the ticket is closed. Releasing and deploying are not part of it.

**Before Ready** there is an optional first part, called refinement, that turns rough ideas into tickets. It can be switched off (`refinement: off`); tickets are then written by hand. Ideas that the factory's own Claude sessions come up with are scored, but wait until a person picks them.

**When something goes wrong:**

- A change that fails the check or the tests goes back to the builder with the reasons. After three such rounds (a setting), the next failure moves the ticket to Blocked.
- A ticket that needs access or a decision waits in Blocked, with the reason on it.
- When Claude cannot be reached or its usage limit is hit, no new work starts until it is available again.

**A person merges** when the repository does not require any tests, or when the change touches protected files: `.github/`, and by default `CLAUDE.md`, `AGENTS.md` and `factory/`.

## Results so far

On 22 December 2026 the factory merged 11 pull requests in linkcheck, [3](https://github.com/eoin-james-factory-lab/linkcheck/pull/3) to [13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13): ten code changes and [one research report](https://github.com/eoin-james-factory-lab/linkcheck/pull/12). Seven of the tickets were written by hand and four came from ideas. One ticket (pull request 3) stopped in Blocked and went on after a person released it.

The checker, which could only read then, passed all 11. A later review [found bugs in two of them](https://github.com/eoin-james-factory-lab/agent-factory/pull/111), which is why the checker now runs the code. In a local test with three prepared changes, the new checker rejected the two faulty ones and passed the correct one. It has not judged a live ticket yet.

A trial with at least 15 ideas comes next:

| Trial of 15 ideas | Result |
| --- | --- |
| Ideas that became merged code | TBD after the trial |
| Tickets sent back to the builder at least once | TBD after the trial |
| Tickets that needed a person | TBD after the trial |
| Median time from idea to merged code | TBD after the trial |
| Claude tokens for each merged ticket | TBD after the trial |

## Try it

**Without an account.** The tests run the whole path against a stand-in for GitHub and Claude. On a Mac with Python 3.12 or newer and Xcode's command line tools:

```sh
git clone https://github.com/eoin-james-factory-lab/agent-factory.git
cd agent-factory
tests/run-all.sh --noclaude v1_ticket   # a ticket goes from a text file to Done
```

**On a GitHub organization.** Needed:

- a Mac that stays on power with its lid open, Python 3.12 or newer, git, the [`gh` command](https://cli.github.com), and [uv](https://docs.astral.sh/uv/) for Python projects that use it;
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) with a Claude login. The factory's sessions count towards that login's usage;
- owner rights in the organization, and a repository in it. If its main branch does not require a passing test run, the factory still builds and checks, and a person merges.

1. Give the factory a long-lived Claude login. The second command asks for the token that the first one prints:

   ```sh
   claude setup-token
   security add-generic-password -s agent-factory-claude-token -a claude -w
   ```

2. Sign in to GitHub and run the installer from the cloned folder. It creates a private repository called `work` for ideas and tickets, a project board, and a background service on the Mac:

   ```sh
   export PATH="$PWD/bin:$PATH"
   gh auth refresh -s admin:org,project,workflow
   factory install <org> --app-id <App ID> --installation-id <installation ID> --repo <org>/<repo>
   ```

   The two numbers belong to a GitHub App, the factory's own identity on GitHub. [The install guide](docs/v1/install.md) says how to make it. The installer prints the steps only a person can do; after those, run it again until it prints `no changes`.

3. Write a ticket in a file. This example, `ticket.md`, is for linkcheck:

   ```markdown
   ### Problem

   The output does not say on which line a link is.

   ### How to reproduce

   Run `linkcheck README.md`.

   ### Done when

   - [ ] Each link is printed with its line number (verify: test: tests/test_lines.py)
   ```

4. File it and start the factory:

   ```sh
   factory ticket file <org> --title "Print the line of each link" --type Fix --priority p2 --size S ticket.md
   factory start <org>
   factory status <org>   # what it is doing
   factory pause <org>    # stop taking new work
   ```

Rough ideas go in through Claude Code: start it with `claude --plugin-dir <the cloned folder>` and type `/agent-factory:braindump`.

## What comes with it

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/parts-dark.svg">
  <img src="docs/images/parts-light.svg" width="640" alt="Six parts. The factory itself: delivery, from ticket to merged code; control, with the loop, time limits, pause and blocked tickets; github, everything that talks to GitHub. Extras: ideas, from raw idea to clear ticket; reports, with Discord messages and daily and weekly results; setup, with the installer and the project board.">
</picture>

Without Discord, the factory works the same and its messages are only in its log. Its limits and rules are settings in one file in the `work` repository, which is read again on every pass.

## What it does not do

- It does not release, deploy or watch running software.
- It works on one ticket at a time, on one Mac, for one organization. Linux and Windows are not supported.
- It is made for small tickets. Its builder has no network access, so it cannot add a new package.
- Its checker can miss faults, as the results above show. A repository's own tests matter as much as the checker.
- Its sandbox is the one built into macOS, not a separate computer or user. It is meant to contain mistakes, not a determined attacker. Research sessions can open any web page.

Not shown yet on live tickets: a change sent back and repaired, the installer on a new organization, a weekly results page merged by the factory, and a real session trying to get out of its sandbox. The first three are covered by tests against stand-ins.

## Evidence

Each command runs from the cloned folder on a Mac, with stand-ins for GitHub and Claude.

| Claim | Evidence |
| --- | --- |
| It opens and merges pull requests by itself | [11 merged pull requests](https://github.com/eoin-james-factory-lab/linkcheck/pulls?q=is%3Apr+is%3Amerged+author%3Aapp%2Feoin-james-agent-factory) |
| Code merges only after a PASS and green required tests; protected files wait for a person | `tests/run-all.sh --noclaude v1_merge` |
| A PASS counts only with a command and its result for each "Done when" line | `tests/run-all.sh --noclaude v1_check` |
| The checker rejected two faulty changes prepared for it | [Pull request 111](https://github.com/eoin-james-factory-lab/agent-factory/pull/111) |
| Claude sessions never get the GitHub login, and nothing the checker writes reaches the pull request | `tests/run-all.sh --noclaude v1_build` |
| After a crash the loop goes on without losing or repeating a step; pause and start work | `tests/run-all.sh --noclaude v1_loop` |
| Tickets are built with refinement switched off | `tests/run-all.sh --noclaude v1_shaping` |
| An outage of Claude stops new work, and the work goes on afterwards | `tests/run-all.sh --noclaude v1_blocks` |
| The installer sets up an empty organization, and a second run changes nothing | `tests/run-all.sh --noclaude v1_install` |
| All tests of the main branch | [Test runs](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain) |

## Read more

- [Install guide](docs/v1/install.md)
- [How the steps connect](docs/v1/pipeline.md), for people who want to change the code
- [What is measured](docs/v1/telemetry.md)
- [Changelog](CHANGELOG.md)

The other pages in `docs/` describe the prototype.

## License

MIT. See [LICENSE](LICENSE).
