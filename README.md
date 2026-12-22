# Agent Factory

[![tests](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain)

Agent Factory works through small, clearly described tickets on GitHub and turns them into merged pull requests, using Claude; once a ticket is in the queue, a person is needed only when it is stuck, needs a rethink, or changes something that a person must merge. An ordinary program runs the process: one Claude session builds each change, a second one checks it, and the program merges it by itself only after a passed check and with the repository's own tests passing.

> **Status:** the version described here is in development and not released. The existing tag `v1.0.0` is something else: an earlier prototype with different commands ([its README](https://github.com/eoin-james-factory-lab/agent-factory/blob/33bdbeaa02f90b98f10f2fb327d83922ab866008/README.md)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/left-to-right-dark.svg">
  <img src="docs/images/left-to-right-light.svg" width="640" alt="Read from left to right. Optional first part: a person's idea is scored and shaped into a ticket by Claude. Every ticket then meets the Ready gate, where the program lets only complete tickets through. The factory: Ready, Build by Claude, Check by Claude, Tests on GitHub, Merge by the program, Done. A failure or a conflict goes back to Build. A stuck ticket waits in Blocked and a person is told what it needs.">
</picture>

**When it fits:** a GitHub organization has a list of small fixes, small features or questions to research, and each ticket can say how its result is checked. For code, the project should be in Python and use the package manager [uv](https://docs.astral.sh/uv/), or need no packages. Before a build starts, the program installs what the project's `uv.lock` file lists, and nothing else. Each package must be available ready-built (as a wheel), and a project that is itself a package must list its build backend in that file.

**See it work:** [the pull requests it opened and merged](https://github.com/eoin-james-factory-lab/linkcheck/pulls?q=is%3Apr+is%3Amerged+author%3Aapp%2Feoin-james-agent-factory) in linkcheck, its test project: a small public command-line tool that lists the links in a text file.

## One ticket, from note to merged code

This ticket went through on 22 December 2026 (times in UTC). The pull request is public and contains the full ticket. The note, the verdict and the times before the pull request come from the factory's private `work` repository and its event log, so they are quoted here and cannot be opened.

1. **Note, 12:46.** A rough note with three thoughts was filed, and two of them were kept as ideas. A Claude session played the person here: it wrote the note and made the choice. The fault in the note is real. The one about the fault begins like this:

   ```text
   linkcheck again. so i have [x](x.md "<!--") in a page, a title
   with a comment opener in it, and then [a](a.md) and a real comment
   further down. it lists NOTHING.
   ```

2. **Ticket, 12:55.** One Claude session scored the idea for value and size, which decides whether an idea goes on, waits or is set aside. Another rewrote it as a ticket ("Shape" in the picture): the problem, a command that shows it, and four "Done when" lines that can each be checked. One of them:

   ```text
   The three cases listed as "must stay as they are" give the targets
   named in the ticket (verify: test: cases for them in
   tests/test_cli.py pass)
   ```

   The Ready gate, a check made by the program and not by Claude, found the ticket complete. The ticket then waited 18 minutes while another ticket was worked on.

3. **Code change, 13:21.** A Claude session wrote the fix and its tests in a throwaway copy of the repository. The program opened [pull request 13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13).

4. **Verdict, 13:25.** A second Claude session, which had not seen the first one work, compared the change with the ticket:

   > PASS. All four Done-when lines are met [...] I ran nothing, so test and lint results rest on reading the code and on CI [...]

   "Lint" is a check of code style, and "CI" is the automatic test run on GitHub. The checker of this run could only read. The present one [runs the code and tries cases of its own](https://github.com/eoin-james-factory-lab/agent-factory/pull/111).

5. **Merge, 13:28.** [The repository's tests](https://github.com/eoin-james-factory-lab/linkcheck/actions/runs/51068001613) were green, so the program merged the change ([the diff](https://github.com/eoin-james-factory-lab/linkcheck/pull/13/files)) and closed the ticket: 42 minutes after the note.

After the ideas were filed, nobody touched the ticket, the pull request or the project board on GitHub that shows where each ticket is.

## Where it begins and ends

**It begins at Ready.** A new ticket enters the queue only through the Ready gate: the program checks that every required section is there and that each "Done when" line says how it is verified.

**It ends at Done.** The change is merged into the main branch and the ticket is closed. Releasing and deploying are not part of it.

**Before Ready** there is an optional first part, called refinement, that turns rough ideas into tickets. It can be switched off (`refinement: off`); tickets are then written by hand. Claude sessions may also file ideas they come across while working. Those are never built until a person picks them. Any idea with a low score is set aside, and closed after 90 days (a setting).

**When something goes wrong:**

- A change that fails the check or the tests, or that conflicts with newer code when it is merged, goes back to the builder with the reasons. This happens at most three times for one ticket (a setting); after another failure the ticket moves to Blocked.
- A ticket that needs access or a decision waits in Blocked, with the reason on it.
- A ticket whose idea turns out to be wrong goes to Rethink, where a person reworks or drops it.
- When Claude cannot be reached or its usage limit is hit, no new work starts until it is available again.

**A person merges** when the repository does not require any tests, or when the change touches protected files: `.github/`, and by default `CLAUDE.md`, `AGENTS.md` and `factory/`.

## Results so far

On 22 December 2026 the factory merged 11 pull requests in linkcheck, [3](https://github.com/eoin-james-factory-lab/linkcheck/pull/3) to [13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13): ten code changes and [one research report](https://github.com/eoin-james-factory-lab/linkcheck/pull/12). Seven began as finished tickets and four as ideas. All of this was test material written by Claude sessions, not requests from users. One ticket (pull request 3) stopped in Blocked because of a fault in the factory; the fault was repaired and the ticket was moved back to Ready by hand, also by a Claude session.

The checker of those runs could only read, and it passed all 11, including [two in which a later review found bugs](https://github.com/eoin-james-factory-lab/agent-factory/pull/111). The present checker runs the code. In a local test with real Claude sessions it was given three changes made for the purpose: it rejected the two that were faulty and passed the correct one. It has not judged a live ticket yet.

A trial comes next, in which at least 15 ideas should become merged code:

| Trial | Result |
| --- | --- |
| Ideas that became merged code | TBD after the trial |
| Tickets sent back to the builder at least once | TBD after the trial |
| Tickets that needed a person | TBD after the trial |
| Median time from idea to merged code | TBD after the trial |
| Claude tokens for each merged ticket | TBD after the trial |

## Try it

**Without signing in to anything.** The tests run against stand-ins: small programs that answer in place of GitHub and Claude. The test below takes a ticket from a text file to Done. On a Mac with Python 3.12 or newer and Xcode's command line tools:

```sh
git clone https://github.com/eoin-james-factory-lab/agent-factory.git
cd agent-factory
tests/run-all.sh --noclaude v1_ticket   # --noclaude: no Claude is used; v1_ticket: the name of the test
```

**On a GitHub organization.** Needed:

- a Mac that stays on power with its lid open (the factory stands still while the Mac sleeps), Python 3.12 or newer, git, the [`gh` command](https://cli.github.com), and uv for Python projects that use it;
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) with a Claude login. The factory's sessions count towards that login's usage;
- owner rights in the organization, and a repository in it. If its main branch does not require a passing test run in GitHub Actions, the factory still builds and checks, and a person merges.

1. Give the factory a Claude login of its own, because its sessions do not use the normal one. The first command prints a token; the second asks for it and stores it in the Mac's keychain:

   ```sh
   claude setup-token
   security add-generic-password -U -s agent-factory-claude-token -a claude -w
   ```

2. Make a GitHub App, as [the install guide](docs/v1/install.md) describes. It is a robot identity that the factory uses on GitHub instead of a person's GitHub account, and it has two numbers that the installer needs.

3. Sign in to GitHub and run the installer from the cloned folder. It creates a private repository called `work` for ideas and tickets, a project board, and a background service on the Mac:

   ```sh
   export PATH="$PWD/bin:$PATH"
   gh auth refresh -s admin:org,project,workflow
   factory install <org> --app-id <App ID> --installation-id <installation ID> --repo <org>/<repo>
   ```

   The installer lists the steps that only a person can do. After those, run it again until only steps that are not wanted are left. The one for the Discord bot is always listed while there is no bot; the factory can start without it. So far it has been tested only against a stand-in for GitHub, not on a new organization.

4. Write a ticket in a file. This example, `ticket.md`, is for a command-line tool called `mytool`:

   ```markdown
   ### Goal

   `mytool --version` prints the version.

   ### Done when

   - [ ] It prints the name and the version (verify: command: mytool --version)
   - [ ] A test covers it (verify: test: tests/test_version.py)

   ### Not in scope

   Other options.
   ```

5. File it and start the factory. The type is `Fix`, `Feature` or `Research`, the priority `p0` (first) to `p3`, and the size `S`, `M` or `L`:

   ```sh
   factory ticket file <org> --title "Add --version" --type Feature --priority p2 --size S ticket.md
   factory start <org>
   factory status <org>   # what it is doing
   factory pause <org>    # stop taking new work
   ```

To hand in rough ideas instead, in an ordinary Claude Code session outside the factory's sandbox, start Claude Code with `claude --plugin-dir <the cloned folder>` and type `/agent-factory:braindump`. It splits loose notes into separate ideas and asks which to keep.

## What comes with it

The program has six parts, named here by what they do. The three on the left do the work from Ready to Done; the three on the right feed it, report on it and set it up.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/parts-dark.svg">
  <img src="docs/images/parts-light.svg" width="640" alt="Six parts. The factory itself: delivery, from ticket to merged code; control, with the loop, time limits, pause and blocked tickets; github, everything that talks to GitHub. Around it: ideas, from raw idea to clear ticket; reports, with Discord messages and daily and weekly results; setup, with the installer and the project board.">
</picture>

"The loop" in the picture is the background service, which looks at the board every few minutes and does the next step for each ticket that has one. Discord is optional: without it, messages are only in the factory's log. The weekly results are a page that the factory adds by pull request to a repository of the owner's choice; it is off until one is chosen. The limits and rules are settings in `factory/config.yaml` in the `work` repository, and a change to them takes effect without a restart.

## What it does not do

- It does not release, deploy or watch running software.
- It works for one organization, on one Mac. It is set to one ticket at a time; more at once has not been tested. It does not run on Linux or Windows.
- It is made for small tickets. The Claude session that builds a change cannot use the network, so it cannot add a new package. Only sessions that work on a Research ticket can open web pages, and they can open almost any.
- Its checker can miss faults, as the results above show. A commit added after the check, or an update of the change to the newest main branch, is covered by the repository's tests alone and not checked again. Those tests matter as much as the checker.
- The commands that the factory's Claude sessions run are held in the sandbox built into macOS, which limits the files and network they can reach. It is not a separate computer or user, and is meant to contain mistakes, not a determined attacker.

Not shown yet on live tickets: a change sent back and repaired, the installer on a new organization, the factory merging its own weekly page of results, and a real session trying to get out of its sandbox. The first three are covered by tests against stand-ins; the last rests on the sandbox's settings.

## Evidence

The commands run tests from the cloned folder on a Mac, against stand-ins for GitHub and Claude.

| Claim | Evidence |
| --- | --- |
| It opens and merges pull requests by itself | [11 merged pull requests](https://github.com/eoin-james-factory-lab/linkcheck/pulls?q=is%3Apr+is%3Amerged+author%3Aapp%2Feoin-james-agent-factory) |
| The program merges only with green required tests; protected files wait for a person | `tests/run-all.sh --noclaude v1_merge` |
| Only a change with a PASS goes on from the check | `tests/run-all.sh --noclaude v1_check` |
| A PASS of the present checker counts only with a command and its result for each "Done when" line | `tests/run-all.sh --noclaude v1_check` |
| The checker rejected two faulty changes prepared for it | [Pull request 111 of this repository](https://github.com/eoin-james-factory-lab/agent-factory/pull/111) |
| The factory's Claude sessions never get the GitHub login, and test files that the checker writes never reach the pull request | `tests/run-all.sh --noclaude v1_build` |
| After a crash of the background service the next one goes on where it stopped. The commands `pause` and `start` work | `tests/run-all.sh --noclaude v1_loop` |
| The factory still builds tickets when refinement is switched off | `tests/run-all.sh --noclaude v1_shaping` |
| An outage of Claude stops new work, and the work goes on afterwards | `tests/run-all.sh --noclaude v1_blocks` |
| The installer sets up an organization that has nothing yet, and a second run changes nothing | `tests/run-all.sh --noclaude v1_install` |
| Tests of the main branch | [Linux, at every change](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain); [the full set on a Mac, scheduled every night](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/nightly.yml) |

## Read more

- [Install guide](docs/v1/install.md)
- [How the steps connect](docs/v1/pipeline.md), for people who want to change the code
- [What is measured](docs/v1/telemetry.md)
- [Changelog](CHANGELOG.md)

Most other pages in `docs/` describe the prototype.

## License

MIT. See [LICENSE](LICENSE).
