# Glossary

Each thing has one name. Names are loosely based on ISA-88, the international standard for batch manufacturing, and may change as the design settles.

```mermaid
flowchart TB
  plugin["Plugin<br/>(installed once)"] --> site["Site"]
  recipe["Site recipe"] --> site
  site --> board["Board"] --> item["Item"] --> run["Run"]
  run --> builder["Builder agent"]
  run --> checker["Checker agent"]
  run --> record["Run record"]
```

| Name | Means |
| --- | --- |
| Claude Code | Anthropic's program that runs Claude agents, in a terminal or an app |
| Plugin | An add-on for Claude Code. The Agent Factory is one plugin, installed once, used by every site |
| Site | A walled place that runs the factory, with its own repo, board, logins and rules. A site can't see other sites. From ISA-88's Site |
| Site recipe | What a site brings: its own words, kinds of work and rules, added to the factory's core without changing it. From ISA-88's Site recipe |
| Core | The part of the plugin every site shares: the steps, the states and the rules for every site |
| Kind of work | One way of doing a type of item, such as "small text change". It lists the steps and the checks. Defined in the site recipe |
| Repo | A project's code and its history, kept on GitHub (a website that stores code) |
| Board | A site's list of items: the issues in its GitHub repo |
| Item | One piece of work handed to a site: one GitHub issue |
| Run | One try at an item, from start to Complete or Held |
| Builder agent | The Claude session that does the work and opens the pull request |
| Checker agent | A separate, fresh Claude session that judges the work. It never built it and can't change it |
| Pull request | A proposed change on GitHub, merged only when the checker passes it |
| Run record | The written account of one run: each state, the recipe version, the checker's verdict and the links |
| Held | The run is stuck and waiting for a person. The run record says why |
| Wall | What keeps a site apart: its own Claude config folder, its own GitHub token, deny rules and the sandbox |
| GitHub token | A password for programs. Each site's token opens only that site's repo |
| Sandbox | Claude Code's limit on what shell commands may read, write and reach |
| Personal CLAUDE.md | Your own instruction file in `~/.claude`. It applies to your chats outside any site and never loads inside one |

## ISA-88 reference

| Model | Levels, top to bottom |
| --- | --- |
| Physical | Enterprise → Site → Area → Process cell → Unit → Equipment module → Control module |
| Recipe | General recipe → Site recipe → Master recipe → Control recipe |
| Procedural | Procedure → Unit procedure → Operation → Phase |
