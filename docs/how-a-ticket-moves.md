# How a ticket moves

The steps of the picture in the [README](../README.md#diagram), on one real ticket, and what happens when something goes wrong.

## One ticket, from idea to merged code

This ticket went through the trial on 22 and 23 December 2026 (times in UTC). The pull request is public and contains the full ticket. What is marked *(private record)* comes from the factory's private `work` repository, its event log or the project's private notes, and cannot be opened. That includes every time of day below.

1. **Idea, 23:16.** One of the 20 ideas of the trial, drafted and approved by Claude sessions. It begins *(private record)*:

   ```text
   `linkcheck big.md | head -1` prints the first line and then a Python
   `BrokenPipeError`, because `head` closes the pipe once it has its line.
   Stop quietly instead, as other command-line tools do.
   ```

2. **Score and Shape, 23:34 to 23:40.** One Claude session scored the idea for value and size, which decides whether an idea goes on, waits or is set aside. Another rewrote it as a ticket: the problem, how to reproduce it, and five "Done when" lines that can each be checked. One of them:

   ```text
   With an output of one line and a pipe that is already closed, linkcheck
   also writes nothing on stderr and exits with 1, both with and without
   `--count` (verify: test: the new short-output test in tests/test_cli.py
   fails before and passes after)
   ```

   The Ready gate, a check made by the program and not by Claude, found the ticket complete. The factory took it for building at 23:43.

3. **Build, 23:47.** A Claude session wrote the fix and its tests in a throwaway copy of the repository. The program opened [pull request 15](https://github.com/eoin-james-factory-lab/linkcheck/pull/15).

4. **Check, 23:57.** A second Claude session, which had not seen the first one work, ran the code and tried cases of its own. One failed, and it sent the ticket back *(private record)*:

   > Only stderr's reader is gone and the missing file comes before two good files [...] linkcheck stops at the error message and never lists one.md or two.md

5. **Build and Check again, 00:00 to 00:08.** The builder [fixed it](https://github.com/eoin-james-factory-lab/linkcheck/pull/15/commits/415d1f0d0dcb8a313f67872f81d1425b9175fce2), and the second check passed.

6. **Tests and Merge, 00:13.** [The repository's tests](https://github.com/eoin-james-factory-lab/linkcheck/actions/runs/51203952862) were green, so the program merged the change and closed the ticket: 30 minutes after it took the ticket for building.

The event log records no move by a person on this ticket *(private record)*.

## Where it begins and ends

**It begins at the Ready gate.** The program checks that every required section is there and that each "Done when" line says how it is verified. A ticket that passes is Ready. From there on, a person is needed only when the ticket is stuck, needs a rethink, or must be merged by one.

**It ends at Done.** The change is merged into the main branch of the ticket's repository, and the ticket is closed. Releasing and deploying are not part of it.

**Before the gate** there is an optional first part, called refinement, that turns rough ideas into tickets. It can be switched off (`refinement: off`); tickets are then written by hand. Claude sessions may also file ideas they come across while working. Those are never built until a person picks them. An idea that scores too low to be shaped waits until it is scored again or a person picks it. One that scores lower still is set aside, and closed after 90 days (the scores and the days are settings). Very small ones are collected in one ticket for each repository, called "Chores".

**When something goes wrong:**

- A change that fails the check or the tests, or that clashes with newer code when it is merged, goes back to the builder with the reasons. This happens at most three times for one ticket (a setting); after another failure the ticket moves to Blocked.
- A ticket that needs access or a decision waits in Blocked, with the reason on it.
- A ticket whose idea turns out to be wrong goes to Rethink, where a person reworks or drops it.
- When Claude cannot be reached or its usage limit is hit, no new work starts until it is available again.

When the program merges and when a person must: see [Who merges](../README.md#who-merges). Which code does which step: see the [folder map](README.md).
