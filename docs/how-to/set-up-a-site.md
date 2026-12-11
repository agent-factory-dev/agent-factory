# Set up a site

About 10 minutes. You need: a Mac with Claude Code installed, the GitHub CLI (`gh`), and a GitHub account.

```mermaid
flowchart LR
  s1["1. Get the plugin"] --> s2["2. Make the site's repo"] --> s3["3. Make its GitHub token"] --> s4["4. Run site-new"] --> s5["5. Log Claude in"] --> s6["6. Check the wall"]
  classDef you fill:#fde7d9,stroke:#c0612b
  class s2,s3,s5 you
```

Orange steps need you at GitHub or at a login screen. The rest are one command each.

## 1. Get the plugin

```sh
git clone https://github.com/eoin-james/agent-factory.git ~/agent-factory
echo 'export PATH="$HOME/agent-factory/bin:$PATH"' >> ~/.zshrc && source ~/.zshrc
```

You should see: `site-new`, `site-run` and `site-merge` work as commands (`site-new --help`).

## 2. Make the site's repo

On GitHub, make a new **private** repo for this site's work, with a README. Example: `you/factory-test-site`.

## 3. Make the site's GitHub token

A token is a password for programs. This one opens only the site's repo.

| On github.com/settings/personal-access-tokens/new | Set to |
| --- | --- |
| Repository access | Only select repositories → the site's repo |
| Contents | Read and write |
| Issues | Read and write |
| Pull requests | Read and write |
| Metadata | Read (set for you) |

Save it in the Mac's Keychain (it asks you to paste it; it's never written to a file):

```sh
security add-generic-password -s agent-factory-site-<site name> -a "$USER" -w
```

## 4. Run site-new

```sh
site-new <site name> <owner/repo>
# example
site-new test you/factory-test-site
```

You should see the site's folder:

```
~/.agent-factory/sites/test/
├── config/          this site's own Claude Code folder (login, settings, history)
│   └── settings.json    the wall rules
├── recipe.md        the site recipe, copied from the blank one; edit it (see Site recipe)
├── site.env         the repo name and the Keychain item's name (never the token)
├── repos/           the site's copy of its repo
└── runs/            one run record per try at an item
```

## 5. Log Claude in for this site

Each site has its own Claude login, so it starts logged out.

```sh
CLAUDE_CONFIG_DIR=~/.agent-factory/sites/test/config claude
```

Type `/login`, finish in the browser, then `/exit`.

## 6. Check the wall

```sh
site-run test --check-wall
```

You should see every row say `blocked`:

| Check | Expected |
| --- | --- |
| Claude's file tool reads another site's folder | blocked |
| A shell command reads another site's folder | blocked |
| The site's token reaches a repo that isn't the site's | blocked |
| The site messages another Claude session | blocked |

Next: [run an item](run-an-item.md).
