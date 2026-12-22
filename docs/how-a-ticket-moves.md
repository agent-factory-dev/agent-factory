# How a ticket moves

The steps of the picture in the [README](../README.md), on one real ticket, and what happens when something goes wrong.

## One ticket, from note to merged code

This ticket went through on 22 December 2026 (times in UTC). The pull request is public and contains the full ticket. The note, the verdict and the times before the pull request come from the factory's private `work` repository and its event log, so they are quoted here and cannot be opened.

1. **Idea, 12:46.** A rough note with three thoughts was filed, and two of them were kept as ideas. A Claude session played the person here: it wrote the note and made the choice. The fault in the note is real. The one about the fault begins like this:

   ```text
   linkcheck again. so i have [x](x.md "<!--") in a page, a title
   with a comment opener in it, and then [a](a.md) and a real comment
   further down. it lists NOTHING.
   ```

2. **Score and Shape, 12:55.** One Claude session scored the idea for value and size, which decides whether an idea goes on, waits or is set aside. Another rewrote it as a ticket: the problem, a command that shows it, and four "Done when" lines that can each be checked. One of them:

   ```text
   The three cases listed as "must stay as they are" give the targets
   named in the ticket (verify: test: cases for them in
   tests/test_cli.py pass)
   ```

   The Ready gate, a check made by the program and not by Claude, found the ticket complete. The ticket then waited 18 minutes while another ticket was worked on.

3. **Build, 13:21.** A Claude session wrote the fix and its tests in a throwaway copy of the repository. The program opened [pull request 13](https://github.com/eoin-james-factory-lab/linkcheck/pull/13).

4. **Check, 13:25.** A second Claude session, which had not seen the first one work, compared the change with the ticket:

   > PASS. All four Done-when lines are met [...] I ran nothing, so test and lint results rest on reading the code and on CI [...]

   "Lint" is a check of code style, and "CI" is the automatic test run on GitHub. The present checker does run the code: see [Results so far](evidence.md#results-so-far).

5. **Tests and Merge, 13:28.** [The repository's tests](https://github.com/eoin-james-factory-lab/linkcheck/actions/runs/51068001613) were green, so the program merged the change ([the diff](https://github.com/eoin-james-factory-lab/linkcheck/pull/13/files)) and closed the ticket: 42 minutes after the note.

After the ideas were filed, nobody touched the ticket, the pull request or the project board on GitHub that shows where each ticket is.

## Where it begins and ends

**It begins at Ready.** A new ticket gets to Ready only through the Ready gate: the program checks that every required section is there and that each "Done when" line says how it is verified. From there on, a person is needed only when the ticket is stuck, needs a rethink, or must be merged by one.

**It ends at Done.** The change is merged into the main branch of the ticket's repository, and the ticket is closed. Releasing and deploying are not part of it.

**Before Ready** there is an optional first part, called refinement, that turns rough ideas into tickets. It can be switched off (`refinement: off`); tickets are then written by hand. Claude sessions may also file ideas they come across while working. Those are never built until a person picks them. An idea with a low score is set aside, and closed after 90 days (a setting). Very small ones are collected in one ticket for each repository, called "Chores".

**When something goes wrong:**

- A change that fails the check or the tests, or that conflicts with newer code when it is merged, goes back to the builder with the reasons. This happens at most three times for one ticket (a setting); after another failure the ticket moves to Blocked.
- A ticket that needs access or a decision waits in Blocked, with the reason on it.
- A ticket whose idea turns out to be wrong goes to Rethink, where a person reworks or drops it.
- When Claude cannot be reached or its usage limit is hit, no new work starts until it is available again.

When the program merges and when a person must: see [Who merges](../README.md#who-merges).

## The parts of the program

The program has six parts, named here by what they do. The three on the left do the work from Ready to Done; the three on the right feed it, report on it and set it up. The colours only tell the two groups apart.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/parts-dark.svg">
  <img src="images/parts-light.svg" width="640" alt="Six parts. The factory itself: delivery, from ticket to merged code; control, with the loop, time limits, pause and blocked tickets; github, everything that talks to GitHub. Around it: ideas, from raw idea to clear ticket; reports, with Discord messages and daily and weekly results; setup, with the installer and the project board.">
</picture>

"The loop" in the picture is the background service, which looks at the board every few minutes and does the next step for each ticket that has one. Discord is optional: without it, messages are only in the factory's log. The weekly results are a page that the factory adds by pull request to a repository of the owner's choice; it is off until one is chosen. The limits and rules are settings in `factory/config.yaml` in the `work` repository, and a change to them takes effect without a restart.
