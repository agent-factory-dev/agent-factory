# Evidence and limits

What the factory has done so far, what it does not do, and how to check the main claims.

## Results so far

On 22 December 2026 the factory merged 11 pull requests in [linkcheck](https://github.com/eoin-james-factory-lab/linkcheck), its test project: a small public command-line tool that lists the links in a text file. They are the pull requests [3](https://github.com/eoin-james-factory-lab/linkcheck/pull/3) to [13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13): ten code changes and [one research report](https://github.com/eoin-james-factory-lab/linkcheck/pull/12). Seven began as finished tickets and four as ideas. All of this was test material written by Claude sessions, not requests from users. One ticket (pull request 3) stopped in Blocked because of a fault in the factory; the fault was repaired and the ticket was moved back to Ready by hand, also by a Claude session.

The checker of those runs could only read, and it passed all 11, including [two in which a later review found bugs](https://github.com/eoin-james-factory-lab/agent-factory/pull/111). The present checker runs the code and tries cases of its own. In a local test with real Claude sessions it was given three changes made for the purpose: it rejected the two that were faulty and passed the correct one. [Pull request 111 of this repository](https://github.com/eoin-james-factory-lab/agent-factory/pull/111) describes that test; the sessions themselves are not published. It has not judged a live ticket yet.

A trial comes next, in which at least 15 ideas should become merged code:

| Trial | Result |
| --- | --- |
| Ideas that became merged code | TBD after the trial |
| Tickets sent back to the builder at least once | TBD after the trial |
| Tickets that needed a person | TBD after the trial |
| Median time from idea to merged code | TBD after the trial |
| Claude tokens for each merged ticket | TBD after the trial |

## What it does not do

- It does not release, deploy or watch running software.
- It works for one organization, on one Mac. It is set to one ticket at a time; more at once has not been tested. It does not run on Linux or Windows.
- One ticket is meant to be one change that a single Claude session can build. A bigger idea is split into several tickets when Claude shapes it. The Claude session that builds a change cannot use the network, so it cannot add a new package. Only sessions that work on a Research ticket can open web pages, and they can open almost any.
- Its checker can miss faults, as the results above show. A commit added after the check, or an update of the change to the newest main branch of its repository, is covered by the repository's tests alone and not checked again. Those tests matter as much as the checker.
- The commands that the factory's Claude sessions run are held in the sandbox built into macOS, which limits the files and network they can reach. It is not a separate computer or user, and is meant to contain mistakes, not a determined attacker.

Not shown yet on live tickets: a change sent back and repaired, the installer on a new organization, the factory merging its own weekly page of results, and a real session trying to get out of its sandbox. The first three are covered by tests against stand-ins; the last rests on the sandbox's settings.

## Claims and how to check them

The commands run tests from the cloned folder on a Mac, against stand-ins for GitHub and Claude; `--noclaude` means that no Claude is used.

| Claim | Evidence |
| --- | --- |
| It opens and merges pull requests by itself | [11 merged pull requests](https://github.com/eoin-james-factory-lab/linkcheck/pulls?q=is%3Apr+is%3Amerged+author%3Aapp%2Feoin-james-agent-factory) |
| The program merges only with green required tests; protected files wait for a person | `tests/run-all.sh --noclaude v1_merge` |
| Only a change with a PASS goes on from the check | `tests/run-all.sh --noclaude v1_check` |
| A PASS of the present checker counts only with a command and its result for each "Done when" line | `tests/run-all.sh --noclaude v1_check` |
| A research ticket goes through the real steps, from Ready to Done | `tests/run-all.sh --noclaude v1_research` |
| The factory does not hand its GitHub login to its Claude sessions, and test files that the checker writes never reach the pull request | `tests/run-all.sh --noclaude v1_build` |
| After a crash of the background service the next one goes on where it stopped. The commands `pause` and `start` work | `tests/run-all.sh --noclaude v1_loop` |
| With refinement switched off, ideas stay where they are and Ready tickets still go on (with stand-ins for the steps after Ready) | `tests/run-all.sh --noclaude v1_shaping` |
| An outage of Claude stops new work, and the work goes on afterwards | `tests/run-all.sh --noclaude v1_blocks` |
| The installer sets up an organization that has nothing yet, and a second run changes nothing | `tests/run-all.sh --noclaude v1_install` |
| Test results of this repository's main branch | [on Linux, at every change, without the tests that need a Mac](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/tests.yml?query=branch%3Amain); [on a Mac, scheduled every night, without the tests that need Claude](https://github.com/eoin-james-factory-lab/agent-factory/actions/workflows/nightly.yml) |
