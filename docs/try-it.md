# Set up the factory on a GitHub organization

The [README](../README.md#install) has a first try that needs no login. This page is the real set-up.

## Two things to know first

- **A private repository on GitHub's free plan never merges by itself.** GitHub cannot require a check there, so the factory opens the pull request and a person merges it. A public repository, or a paid plan, can require the tests.
- **A Python project must list its build tool in its lock file.** A project that is itself a package names a build backend (for example `hatchling`) under `[build-system]` in `pyproject.toml`. That backend, and `editables` for hatchling, must also be in `uv.lock`, for example as a development dependency. Without it every build stops and the ticket ends in Blocked.

## Which projects it fits

A ticket is a fix, a feature or a question to research, in a repository of a GitHub organization. It has to say how its result is checked. The factory can install packages only for Python projects that use the package manager [uv](https://docs.astral.sh/uv/); other projects work only if their tests need nothing installed. Before a build starts, the program installs what the project's `uv.lock` file lists, and nothing else. Each package must be available ready-built (as a wheel).

## Set it up

All commands run in the folder cloned in the README's first try. Needed:

- a Mac that stays on power with its lid open (the factory stands still while the Mac sleeps), Python 3.11.4 or newer as `python3` (the one macOS ships is older), git, the [`gh` command](https://cli.github.com), and uv for Python projects that use it. `python3` and git must come from the system or Homebrew, not from a folder under the home folder;
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) with a Claude login. The factory's sessions count towards that login's usage;
- a `gh` sign-in (`gh auth login`) with an account that owns the organization;
- a repository in the organization. Whether the factory can merge there by itself depends on its tests: see [Who merges](../README.md#who-merges).

1. Give the factory a Claude login token of its own, because its sessions do not use the normal one. The installer requires it. The first command prints a token; the second asks for it and stores it in the Mac's keychain:

   ```sh
   claude setup-token
   security add-generic-password -U -s agent-factory-claude-token -a claude -w
   ```

2. Make a GitHub App, as [the install guide](install.md#github-identity-an-app-first-choice) describes, and store its private key in the keychain under the name `agent-factory-app-key-<org>`. The App is a robot identity that the factory uses on GitHub instead of a person's GitHub account. It has two numbers that the installer needs.

3. Give the `gh` sign-in the permissions the installer needs, and run the installer. It creates a private repository called `factory-site` for ideas and tickets, a project board, and a background service on the Mac. An organization that is already in use may have issue types, fields or a project that the installer changes and cannot put back: save them first, as [What cannot be put back](install.md#what-cannot-be-put-back) says.

   ```sh
   export PATH="$PWD/bin:$PATH"
   gh auth refresh -s admin:org,project,workflow
   factory install <org> --app-id <App ID> --installation-id <installation ID> --repo <org>/<repo>
   ```

   The first run usually ends with a list of steps that only a person can do, and with exit code 1. That is not an error, unless the output names one. After those steps, run it again until only the optional steps are left; the exit code is then 0. Two steps are optional, and each stays listed until it is done: an alarm at [healthchecks.io](https://healthchecks.io) for when the factory stops, and a Discord bot for messages. The factory can start without either. To stop the alarm step being listed, set `dead_man_keychain_item: null` in `factory/config.yaml` of the `factory-site` repository.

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

5. File it and start the factory. The headings above are those of a `Feature`. A `Fix` needs Problem, How to reproduce and Done when; a `Research` ticket needs Question, Done when and Where to look. Each "Done when" line has the form `- [ ] <what is true> (verify: <kind>: <how>)`, where the kind is `test`, `command`, `file`, `url` or `review`. A `Fix` needs at least one line of the kind `test` or `command`. The type is one of these three, the priority `p0` (first) to `p3`, and the size `S`, `M` or `L`:

   ```sh
   factory ticket file <org> --title "Add --version" --type Feature --priority p2 --size S ticket.md
   factory start <org>
   factory status <org>   # what it is doing
   ```

   To stop it taking new work later:

   ```sh
   factory pause <org>
   ```

To hand in rough ideas instead, in an ordinary Claude Code session outside the factory's sandbox, start Claude Code with `claude --plugin-dir <the cloned folder>` and type `/agent-factory:braindump`. It splits loose notes into separate ideas and asks which to keep.
