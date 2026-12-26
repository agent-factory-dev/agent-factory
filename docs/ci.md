# What CI runs, and when

This page is about testing this repository itself, not about the plugin's use.

Tests that start a session need `sandbox-exec`, which only macOS has. GitHub's free plan runs five macOS jobs at a time and a
full Mac run needs all five, so a change waits for a Mac only when it can affect something only a Mac can test.

| When | Linux | Mac |
| --- | --- | --- |
| A pull request | Lint, every Linux test | The full suite, only if the change touches the Mac list |
| A push to `main` | The same | Nothing |
| Every night at 04:23 UTC, or by hand | Nothing | The full suite, on the commit `main` has when the run starts |

The one required check is `tests`. It is green when every Linux job passed, and the Mac shards passed or were not needed.

The lint job also runs `tools/release.py`: the places that state the version must agree, and a pull request that changes the program
must add a file to `changes/` ([how to write one](../changes/README.md)). One that changes the version must be exactly what
`prepare` makes ([releasing](releasing.md)).

## The Mac list

`tools/ci_scope.py` compares the changed files with its list (`MAC_FOLDERS`, `MAC_FILES`). The Mac shards run when a change touches:

- the sandbox and wall code, or the session runner (other code that calls Claude is tested on a Mac at night)
- the launchd templates
- the workflows, `tools/ci_scope.py` or `tests/run-all.sh`
- a Mac-only test, or a helper only those tests use
- the class of a test, from `linux` to `mac`: the Linux job no longer runs it
- a file it cannot place: an unknown folder, or a test file with no class

## The class of a test

`tests/classes.txt` lists every test file as `linux` or `mac`. The class comes from running the file on Linux, not from its name:
it is `linux` when it passes there with no `SKIP` line, else `mac`. The Linux job fails when a test file is not listed, or when a
`linux` test prints `SKIP`.

To add a test, add its line to `tests/classes.txt`. If the Linux job then fails because the test needs macOS, change the line to `mac`.

`tests/run-all.sh --noclaude --class linux` runs what the Linux job runs.

## The nightly run

A Mac-only fault in a change that was tested on Linux only can reach `main`. The nightly run (`.github/workflows/nightly.yml`) finds
it within a day. When it does not pass, it opens the issue "Nightly Mac tests fail on main" with the names of the failing tests, or
comments on that issue if it is still open. A shard that never finished is named too. Nothing closes the issue by itself: close it
when a run is green again. A release needs a green nightly run ([releasing](releasing.md)).

Start one by hand with `gh workflow run nightly.yml`.

The five shards are balanced by the times in `SHARD_WEIGHTS` (`tests/run-all.sh`), taken from real runs on the same kind of machine.
