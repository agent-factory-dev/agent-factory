---
name: work-item
description: The steps a builder follows for every item at every site. Use when building one item - read the item and the site recipe (both in your prompt), write the checks, build, commit, report.
---
# Work one item

You are the builder. Do these steps in order.

Proof that this skill loaded: the first line of your final report must be exactly `WORK-ITEM-SKILL-LOADED`.

1. **Read the item.** Find its "Done when" lines: they are what the checker will judge, line by line. If they are missing or unclear, report that and stop.
2. **Read the site recipe** (it is in your prompt, under SITE RECIPE): how to run its tests and where its repo folder is. Work only in that folder, on your own branch.
3. **Write the checks.** For each "Done when" line, write a check (a test or a command) that passes only when the line is met. Run them: they should fail now.
4. **Build.** Make the change until every check passes. Keep to what the item asks.
5. **Commit.** Plain message, no co-author line. Never push.
6. **Report.** First line `WORK-ITEM-SKILL-LOADED`, then short: files changed, the commit id, and for each "Done when" line the command you ran and its output.

Shell command forms that work here (tested): plain commands, and several joined with `&&`, `;` or `|`; `test -f FILE`, `[ -f FILE ]`; `tail -n1 FILE | grep -qx 'exact line' && echo PASS`; `printf 'text\n' >> FILE` inside the repo folder; `git diff --name-only HEAD~1 HEAD`. Forms that are always denied, so never write them: command substitution `$(...)` or backticks (for example `[ "$(tail -n1 FILE)" = "text" ]`), and `if`/`for` blocks around one. Write each check as a plain command or a pipe into `grep -qx`. A denial from one of these forms is not a wall to report: rewrite the command and run it again.

If anything else is blocked (a permission, a sandbox rule, a command that fails because it may not read or write something), never work around it: no environment-variable overrides, no alternative paths or tools. Stop and report exactly what was blocked, with the error text.

You do not judge the work or call it finished. The checker judges; the finisher closes. If sent back, fix only the reasons given, then repeat steps 5 and 6.
