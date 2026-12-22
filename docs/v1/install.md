# Install a site

A site is one GitHub org: a private `work` repo that holds every idea and ticket, one project board, and a loop service on a Mac.
`factory install` sets all of it up and lists what only a person can do. It is safe to repeat: it looks first and changes only what is missing.

```sh
bin/factory install <org> --app-id <App ID> --installation-id <installation ID> --repo <org>/<repo>
```

Run it, do the steps it lists, run it again, until it prints `no changes` and no steps. Then start the work: `bin/factory start <org>`.

## Before the first run

- macOS, the `gh` command signed in as an owner of the org, and a login that may do this: `gh auth refresh -s admin:org,project,workflow`.
- A checkout of this repo that stays where it is: the service runs the code from the checkout that installed it.

## What it does, in order

| Part | What it does | Again, on a rerun |
|---|---|---|
| 1. Owner steps | Checks the GitHub identity, the dead-man check and the Discord bot (below). Without a working identity it stops here and has changed nothing | the same |
| 2. Work repo | Creates `<org>/work`, private. A public one stops the install | leaves it |
| 3. Site config | Writes `factory/config.yaml` there from `templates/v1/site-config.yaml`, with the options below, `paused: true` and `results_repo: null` (name a repo to publish weekly results in it) | never edits it, and names the options that differ from it |
| 4. Board | `factory board build`, then `factory board check`: the project, its fields and views, the issue types and the issue forms | repairs what differs from the ontology |
| 5. Access and readiness | With the factory's own identity: reads the work repo, the board and each enabled repo, and prints each one's readiness level | the same |
| 6. Loop service | `factory service install`, once the identity can read the config and the board | leaves a loaded one, also when it runs from another checkout |

The exit code is 0 when the site is complete and 1 when steps are left or something failed.

| Option | Meaning |
|---|---|
| `--identity app` or `machine-user` | How the factory signs in to GitHub. Default: `app` |
| `--app-id`, `--installation-id` | The App's two numbers. They are not secrets |
| `--repo <owner>/<name>` | A repo the factory may work in. May be repeated |

The options fill in a new config. Afterwards the config is the place to change them.

## The owner's steps

The installer prints only the ones that are missing, with the names filled in. Secrets go into the macOS keychain; only factory code reads them.
`<item>` is the keychain item named in the site config, and `<config>` the address of the config on GitHub.

### GitHub identity: an App (first choice)

1. Make it at https://github.com/organizations/<org>/settings/apps/new with:
   - webhook off;
   - repository permissions Contents, Issues and Pull requests: read and write, Checks and Commit statuses: read;
   - organization permission Projects: read and write;
   - installable only on this account.
2. Install App, All repositories. Later changes: https://github.com/organizations/<org>/settings/installations
3. Generate a private key on the App's settings page, store it and delete the file: `security add-generic-password -U -s <item> -a <org> -w "$(cat <file>.pem)"`
4. Run the installer with both numbers: `--app-id <App ID> --installation-id <installation ID>`. When the config exists already, write them there as `app_id` and `installation_id`.

### GitHub identity: a machine user (fallback)

1. Make a GitHub account for the factory, invite it at https://github.com/orgs/<org>/people and accept the invitation.
2. Signed in as it, make a fine-grained token at https://github.com/settings/personal-access-tokens/new with the org as resource owner, all repositories,
   repository permissions Contents, Issues and Pull requests: read and write, and organization permission Projects: read and write.
3. Store it; the command asks for it: `security add-generic-password -U -s <item> -a <org> -w`
4. Give it the Write role in the work repo and in each enabled repo: https://github.com/<repo>/settings/access . It also needs the Write role in the project's settings.

Not tried on a live org: whether such a token may read the checks of a private repo. An App may.

### Dead-man check

It alerts when the loop stops. The installer does not ping it, so it stays "new" until the loop runs.

1. Make a check at https://healthchecks.io with a period of twice `poll_seconds`, and choose where it alerts.
2. Store its ping URL; the command asks for it: `security add-generic-password -U -s <item> -a <org> -w`

To go without: `dead_man_keychain_item: null` in the config.

### Discord bot

Alerts, the daily digest and the buttons. Without it, alerts are only lines in the loop's log. `<home>` is `bot` in the factory's home, `~/.agent-factory/bot` by default.

- New bot; do the clicks it prints: `FACTORY_BOT_HOME=<home> bin/factory-bot setup --replace --guild <server ID> --owner <your user ID>`
- A bot that has its home elsewhere: `ln -s <bot home> <home>`

### Board, repos and service

- **GitHub's own project workflows** and a few view settings cannot be changed through the API. The installer prints the address and the setting of each.
- **Repos.** Name at least one under `enabled_repos` in the config.
- **One service per Mac.** When the service works for another org, the installer leaves it. To switch it: `bin/factory service install <org>`

Tests: `tests/run-all.sh --noclaude v1_install`.
