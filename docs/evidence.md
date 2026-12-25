# Evidence and limits

What the factory has done so far, what it does not do, and how to check the main claims.

Facts marked *(private record)* come from the factory's private `factory-site` repository, its event log or the project's private notes. They are stated here and cannot be opened.

## The trial

On 22 and 23 December 2026 the factory ran by itself on [linkcheck](https://github.com/agent-factory-dev/linkcheck), its test project: a small public command-line tool that lists the links in a text file. It was given 20 ideas, drafted and approved by Claude sessions, with no person reading the list *(private record)*, and worked on one ticket at a time.

| Trial | Result |
| --- | --- |
| Ideas that became merged code | 17 of 20: pull requests [15](https://github.com/agent-factory-dev/linkcheck/pull/15) to [31](https://github.com/agent-factory-dev/linkcheck/pull/31). The target was 15. The other 3 scored too low to be taken up and still wait *(private record)* |
| Tickets the checker sent back to the builder | 5 of the 17, once each; all passed the second time *(private record)* |
| Tickets that needed a person | 1 of the 17: its text no longer fitted code that was merged after it was written, and it waited for a decision *(private record)* |
| Median time from idea to merged code | 3 hours 34 minutes. All ideas were filed together and built one at a time, so this is mostly waiting in line *(private record)* |
| Median time from taking a ticket to its merge | 19 minutes *(private record)* |
| Claude tokens for each merged ticket | median 1.1 million or more, counting cached input. The record leaves out part of some sessions' tokens *(private record)* |

Two weaknesses of the checker are known from the trial. In both it noted the limit and passed the change *(private record)*: one change reports a web address with a user name and password as broken; [pull request 19](https://github.com/agent-factory-dev/linkcheck/pull/19) stopped one rare form of link from being listed, which a later ticket covered ([pull request 25](https://github.com/agent-factory-dev/linkcheck/pull/25)).

## Before the trial

- 11 earlier pull requests, [3](https://github.com/agent-factory-dev/linkcheck/pull/3) to [13](https://github.com/agent-factory-dev/linkcheck/pull/13), were merged with a checker that could only read. It passed all of them, including two in which a later review [found bugs](https://github.com/agent-factory-dev/agent-factory/pull/111). The checker was then replaced by the present one, which runs the code and tries cases of its own.
- A change with a fault planted on purpose, which passed the project's own tests, was rejected by the present checker, repaired by the builder and merged as [pull request 14](https://github.com/agent-factory-dev/linkcheck/pull/14). The planting is a *(private record)*.
- On the same setup, these were tried and behaved as intended *(private record)*: a build whose process was killed was taken up again; a card moved by hand to a place that is not allowed was put back; while Claude could not be reached no work started, and work went on afterwards; a stopped factory raised an alarm; and a second run of the installer changed nothing.

## The first install on a new organization

On 23 and 24 December 2026 the factory was installed on a new, empty organization on GitHub's free plan, with one private repository. One ticket went from idea to Done *(private record)*. A fault in the program stopped it on the way and was [fixed](https://github.com/agent-factory-dev/agent-factory/pull/130), another [delayed it](https://github.com/agent-factory-dev/agent-factory/pull/135), and a person made the merge. The install guide was corrected afterwards.

On 25 December 2026 the factory was taken out of the organization and installed again five times, each time followed by one small idea for the same test project. All five became merged code *(private record)*. The merges were made by hand, because the repository is private and on the free plan. What went wrong on the way:

- in the first run GitHub answered with errors and the installer stopped; it now [waits and goes on](https://github.com/agent-factory-dev/agent-factory/pull/144). GitHub's errors did not come back in the later runs, so only tests with a stand-in for GitHub show this;
- in the third run the ticket asked for a check that the builder is not allowed to run, and was corrected by hand; such a ticket is now [written again before it is built](https://github.com/agent-factory-dev/agent-factory/pull/145);
- in the fourth run the build continued a branch left from an earlier installation, met a merge conflict and resolved it by itself.

Before the fifth run a project board of the same name, holding a card, was placed in the organization. The installer [stopped without changing it](https://github.com/agent-factory-dev/agent-factory/pull/146), and went on after that board was renamed.

## What it does not do

- It does not release, deploy or watch running software.
- A site is one organization, and a Mac runs the background service for one site at a time. It is set to one ticket at a time; more at once has not been tested. It does not run on Linux or Windows.
- One ticket is meant to be one change that a single Claude session can build. A bigger idea is split into several tickets when Claude shapes it. The session that builds a change cannot use the network, so it cannot add a new package. Only sessions that work on a Research ticket can open web pages, and they can open almost any.
- Its checker can miss faults, as the results above show. The program merges only what the checker passed. The same change moved onto a newer main branch is not checked again when git reproduces every file exactly; the repository's tests alone cover that combination. Those tests matter as much as the checker.
- The commands that the factory's Claude sessions run are held in the sandbox built into macOS, which limits the files and network they can reach. It is not a separate computer or user, and is meant to contain mistakes, not a determined attacker.

Not shown yet: an installation in an organization that is already in use, work in a large or older codebase, the factory merging its own weekly page of results, and a button pressed in Discord while the factory is stopped.

## Claims and how to check them

The commands run tests from the cloned folder on a Mac, against stand-ins for GitHub and Claude; `--noclaude` means that no Claude is used.

| Claim | Evidence |
| --- | --- |
| It opens and merges pull requests by itself | Pull requests [3](https://github.com/agent-factory-dev/linkcheck/pull/3) to [31](https://github.com/agent-factory-dev/linkcheck/pull/31) of the test project; each shows the factory's GitHub App as the one that opened and merged it |
| The conditions for a merge without a person are those in [Who merges](../README.md#who-merges) | `tests/run-all.sh --noclaude v1_merge` |
| Only a change with a PASS goes on from the check, and a PASS counts only with a command and its result for each "Done when" line | `tests/run-all.sh --noclaude v1_check` |
| A research ticket goes through every step, from Ready to Done | `tests/run-all.sh --noclaude v1_research` |
| The factory does not hand its GitHub login to its Claude sessions, and files that the checker writes never reach the pull request | `tests/run-all.sh --noclaude v1_build` |
| After a crash of the background service the next one goes on where it stopped. The commands `pause` and `start` work | `tests/run-all.sh --noclaude v1_loop` |
| With refinement switched off, ideas stay where they are and Ready tickets still go on (with stand-ins for the steps after Ready) | `tests/run-all.sh --noclaude v1_shaping` |
| An outage of Claude stops new work, and the work goes on afterwards | `tests/run-all.sh --noclaude v1_blocks` |
| The installer sets up an organization that has nothing yet, and a second run changes nothing | `tests/run-all.sh --noclaude v1_install` |
| Test results of this repository's main branch | [on Linux, at every change, without the tests that need a Mac](https://github.com/agent-factory-dev/agent-factory/actions/workflows/tests.yml?query=branch%3Amain); [on a Mac, scheduled every night, without the tests that need Claude](https://github.com/agent-factory-dev/agent-factory/actions/workflows/nightly.yml) |
