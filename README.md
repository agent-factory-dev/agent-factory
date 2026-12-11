# Agent Factory

A Claude Code plugin that takes pieces of work and gets them done, in walled-off places called sites.

```mermaid
flowchart LR
  you([You]) -- "open an issue" --> board

  subgraph siteA["Site A (walled off)"]
    board["Board<br/>GitHub issues"] --> plugin["Agent Factory plugin<br/>how work is done<br/>+ rules for every site"]
    recipe["Site recipe<br/>this site's words,<br/>kinds of work, rules"] --> plugin
    plugin --> pr["Pull request<br/>merged"]
  end

  subgraph siteB["Site B (walled off)"]
    boardB["Board"] --> pluginB["Same plugin"] --> prB["Pull request"]
    recipeB["B's site recipe"] --> pluginB
  end

  siteA ~~~ siteB
  personal["Your personal CLAUDE.md"] -. "loads into no site" .-x siteA
```

- **Claude Code** is Anthropic's program that runs Claude agents. A **plugin** is an add-on for it.
- A **site** is one walled place that runs the factory. It has its own repo, board, logins and rules, and can't see other sites.
- A **site recipe** is the one file a site brings: its words, its kinds of work and its extra rules.

Every word is explained in the [glossary](docs/glossary.md).

## Start here

| I want to | Read |
| --- | --- |
| Understand how one piece of work gets done | [How it works](docs/how-it-works.md) |
| Set up a new site | [Set up a site](docs/how-to/set-up-a-site.md) |
| Hand a site a piece of work and get it back | [Run an item](docs/how-to/run-an-item.md) |
| Write or change a site recipe | [Site recipe](docs/site-recipe.md) |
