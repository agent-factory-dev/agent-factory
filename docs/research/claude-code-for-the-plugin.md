# What Claude Code gives the plugin

Checked against the docs on 2026-12-12

**Bottom line:** Claude Code already gives us the parts: packaging, helpers, rules, a separate login and settings folder per site, background runs, and a shell sandbox. It does not give us the wall between sites, the board loop, or proof that work is done. Those need our own code (last section).

Words used on this page, once each:

| Word | Plain meaning |
| --- | --- |
| Plugin | A folder of Claude Code add-ons (skills, helpers, hooks) that a person installs in one step |
| Site | A walled place that runs the factory, with its own work, rules and logins (our name, from the names decision) |
| Item | One piece of work the factory takes and completes |
| Config folder | The folder where Claude Code keeps its settings, history, plugins and login. Normally `~/.claude`. The setting `CLAUDE_CONFIG_DIR` points Claude Code at a different one |
| Managed settings | A settings file placed on the machine by an administrator. It beats every other settings file |
| Skill | A folder with a `SKILL.md` file: written instructions Claude loads when the task matches |
| Hook | A script Claude Code runs at a set moment, such as before a tool runs or when a turn ends |
| `CLAUDE.md` | A Markdown file of standing instructions that Claude reads at the start of a session |
| Worktree | A second checkout of a git repo in its own folder, so one repo can be worked on in two places at once |
| Tool server (MCP) | A program that gives Claude extra tools, using the standard way Claude talks to outside tools (the Model Context Protocol, MCP) |
| Turn limit | The most steps a helper may take before it must stop |
| Frontmatter | The block of settings at the top of a helper's or skill's Markdown file |
| Permission mode | A setting for how much Claude may do without asking. `acceptEdits`: edits files without asking. `auto`: a checking model approves or blocks each action. `dontAsk`: anything that would ask is denied. `bypassPermissions`: no questions at all |
| Supervisor | A background program that starts and keeps the background sessions running after the terminal closes |
| Pinned | A session marked to be kept running while idle |
| Agent view | The screen that `claude agents` opens, listing every background session |

## Summary: one row per feature

| Feature | What it gives the plugin | Its biggest limit |
| --- | --- | --- |
| Plugins | Ship skills, helper agents, hooks, tool servers (see Words) and runnable scripts as one installable folder | A plugin cannot ship a CLAUDE.md that loads, and its helper agents ignore their own hooks, tool servers and permission mode |
| Agents (subagents) | Helpers with their own prompt, tools, model and turn limit (see Words); can work in a throwaway worktree | A plugin's helpers cannot carry hooks or a permission mode. Nesting is capped |
| Skills | Reusable written instructions, loaded only when used; can run in a separate helper | They are instructions, not locks. Claude can still skip or drift from them |
| Hooks | Scripts that run at set moments and can block an action | "Fail closed" (block on a hook error) does not work for 4 events, including the end-of-turn one |
| Config folders | A separate login, settings, history and plugin set per folder | Does not separate the machine, git or GitHub logins, or machine-wide managed settings |
| Background sessions | Claude runs without a terminal; many at once; each has a name and a state | Local only, stops if the Mac shuts down, uses subscription quota, and the docs say it may still change |
| Permissions | Allow, ask and deny rules; deny always wins; modes for unattended runs | File-path deny rules cover Claude's own file tools, not everything a shell command can do |
| Sandbox | The operating system limits what shell commands can write and which sites they reach | Covers shell commands only, and Claude can ask to run outside it |

## Plugins

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| One folder holds skills, agents, hooks, tool servers and runnable scripts (`bin/` folder); the plugin's description file `.claude-plugin/plugin.json` is optional | Only `name` is required. A path that leaves the plugin folder does not load | https://code.claude.com/docs/en/plugins-reference.md |
| Every part is named under the plugin name, so an agent `reviewer` in plugin `deploy-tools` is `deploy-tools:reviewer` | The plugin checker (`validate`) reports a name starting with `claude-` or `anthropic-` as an error, and the `init` and `tag` commands refuse it; Claude Code still installs and loads such a plugin (relevant to the open naming question) | https://code.claude.com/docs/en/plugins-reference.md |
| `userConfig` asks the person for values when the plugin is enabled; secret values go to Claude Code's credential store | No `${user_config.*}` value, secret or not, can be used inside shell-form hook commands; use the `CLAUDE_PLUGIN_OPTION_<KEY>` environment variable | https://code.claude.com/docs/en/plugins-reference.md |
| `${CLAUDE_PLUGIN_DATA}` is a folder kept across plugin updates, for state | `${CLAUDE_PLUGIN_ROOT}` changes on every update, so nothing may be written there | https://code.claude.com/docs/en/plugins-reference.md |
| Scripts in `bin/` can be run by name from Claude's shell while the plugin is on | Anthropic's web and desktop apps (claude.ai and Cowork) do not install a plugin that has a `bin/` folder | https://code.claude.com/docs/en/plugins-reference.md |
| A `CLAUDE.md` at the plugin root | Is not loaded as context; put instructions in a skill | https://code.claude.com/docs/en/plugins-reference.md |

## Agents (subagents)

A subagent is a helper that Claude starts to do one job in its own context, then reports back.

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| A helper is a Markdown file with a name, description, optional tool list (`tools`, `disallowedTools`), model and turn limit (`maxTurns`) | Output cut off at the turn limit is marked unfinished | https://code.claude.com/docs/en/sub-agents.md |
| `isolation: worktree` runs the helper in a temporary worktree | The copy branches from the default branch, not the parent's current commit | https://code.claude.com/docs/en/sub-agents.md |
| `background: true` keeps a helper running in the background | The docs say custom helpers already start in the background by default, so this mostly matters for other cases | https://code.claude.com/docs/en/sub-agents.md |
| `memory` gives a helper notes that persist (user, project or local) | Notes are plain files the helper writes itself | https://code.claude.com/docs/en/sub-agents.md |
| Helpers can start helpers, to three layers; at least 20 can run at once | Both limits are settings (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`, `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`) | https://code.claude.com/docs/en/sub-agents.md |
| Helpers shipped in a plugin work like any other | "plugin subagents don't support the `hooks`, `mcpServers`, or `permissionMode` frontmatter fields" (the fields are ignored; `mcpServers` means tool servers) | https://code.claude.com/docs/en/sub-agents.md |
| A parent in `bypassPermissions`, `acceptEdits` or `auto` mode (see Words) overrides the helper's own `permissionMode` | A helper cannot be made stricter than its parent through its own file | https://code.claude.com/docs/en/sub-agents.md |
| `Agent(name)` deny rules stop Claude using a named helper | Applies to Claude's use of helpers, not to other sessions | https://code.claude.com/docs/en/permissions.md |
| Helpers use the same sandbox as the session | Same limits as the sandbox section below | https://code.claude.com/docs/en/sandboxing.md |

## Skills

A skill is a folder with a `SKILL.md`: written instructions Claude loads when the task matches or when a person types `/name`.

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| `SKILL.md` with a short description (always in context) and a body (loaded only when used) | Descriptions are cut at 1,536 characters in the listing, and every listed skill costs context on every turn | https://code.claude.com/docs/en/skills.md |
| A plugin's skills are called `/plugin-name:skill-name` | The plugin name is part of every skill's name | https://code.claude.com/docs/en/skills.md |
| `disable-model-invocation: true` stops Claude starting the skill on its own; `user-invocable: false` makes it Claude-only | Only these two switches control who can start a skill | https://code.claude.com/docs/en/skills.md |
| `context: fork` runs the skill in a fresh helper that does not see the chat | Only makes sense for skills with explicit instructions | https://code.claude.com/docs/en/skills.md |
| `allowed-tools` lets Claude use listed tools without asking while the skill runs | It is not a restriction: other tools still follow normal permissions. Block tools with deny rules | https://code.claude.com/docs/en/skills.md |
| Skills can carry their own hooks | Skills are guidance; "Claude stops following a skill partway through a session" is a documented trouble case | https://code.claude.com/docs/en/skills.md |

## Hooks

A hook is a script (or call) that Claude Code runs at a set moment, such as before a tool runs or when a turn ends.

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| Many events: per session (`SessionStart`), per turn (`Stop`), per tool call (`PreToolUse`, `PostToolUse`), helper start and stop, task events, worktree events and more | `PostToolUse` cannot undo: the tool already ran | https://code.claude.com/docs/en/hooks.md |
| Five handler types: shell command, web call, tool-server call, prompt to a model, helper agent | Agent hooks are "experimental and may change" | https://code.claude.com/docs/en/hooks.md |
| Exit code 2 (or a JSON `deny`) blocks the action on events that can block, including `PreToolUse`, `UserPromptSubmit`, `Stop` and `TaskCompleted` (a task is marked finished) | Many events cannot block (`PostToolUse`, `SessionStart`, `Notification` and others) | https://code.claude.com/docs/en/hooks.md |
| `"onFailure": "block"` makes a failed or timed-out hook block the action | Has no effect on `Stop`, `SubagentStop` (a helper ends), `TaskCompleted` or `TeammateIdle` (a teammate session goes idle). By default a failing hook lets the action go ahead | https://code.claude.com/docs/en/hooks.md |
| A blocking hook beats an allow rule: exit 2 stops the call before permission rules run | A hook's "allow" does not beat a deny or ask rule | https://code.claude.com/docs/en/permissions.md |
| Hooks can be set in user, project and local settings, managed settings, a plugin, a skill or a helper | Hooks run outside the sandbox with the person's full access | https://code.claude.com/docs/en/sandboxing.md |
| Default time limit: 600 seconds for a command hook, 30 for a prompt hook, 60 for an agent hook | A timed-out `PreToolUse` hook does not block unless `onFailure` is `block` | https://code.claude.com/docs/en/hooks.md |

## Config folders (`CLAUDE_CONFIG_DIR`)

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| Setting `CLAUDE_CONFIG_DIR` makes Claude Code keep personal settings, session history, plugins and its state file `.claude.json` in that folder instead of `~/.claude` | Does not move project files (`.claude/` in a repo), git, GitHub or ssh logins, or managed settings | https://code.claude.com/docs/en/claude-directory.md |
| "Each directory has its own settings, session history, and claude.ai login or API key" | Two Claude Console sign-ins (Anthropic's pay-per-use developer accounts) without an API key are not separated; they live outside the folder | https://code.claude.com/docs/en/authentication.md |
| On macOS the login entry in Keychain (Apple's password store) is keyed to the folder, so a different folder reads a different entry | A folder with no login cannot start a session (our own test, 2026-12-11, in the design research) | https://code.claude.com/docs/en/authentication.md |
| `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` (a one-year token from `claude setup-token`) can be passed per site as an environment variable | The token cannot set up Remote Control (steering a session from another device) or fetch claude.ai connectors (links to outside apps set up on the claude.ai website); the API key is used instead of the subscription | https://code.claude.com/docs/en/authentication.md |
| Paths in settings must be absolute | A project or local settings file cannot set `CLAUDE_CONFIG_DIR`; it has to be set when `claude` starts | https://code.claude.com/docs/en/env-vars.md |
| The background-session supervisor (see Words) uses the folder too, as a separate instance with its own sessions | `child-logs/` (logs of device-steering sessions) stays in `~/.claude` | https://code.claude.com/docs/en/agent-view.md and https://code.claude.com/docs/en/claude-directory.md |
| Plugins installed under a site's config folder stay in that folder | The docs do not say that skills, helpers or hooks in the personal folder stop loading; only that "personal settings, session history, plugins" move | https://code.claude.com/docs/en/claude-directory.md |

## Background sessions (`claude --bg`)

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| `claude --bg "<prompt>"` runs a session with no terminal; `--name` names it; `--agent <name>` runs it as a named helper | `--bg` with `-p` is rejected. A `--agent` name that does not exist fails the launch | https://code.claude.com/docs/en/agent-view.md |
| `claude agents` lists all sessions; `claude attach`, `logs` and `stop` manage one; `claude agents --json --all` prints state for scripts | Do not read `~/.claude/jobs/` directly: it is not a stable interface | https://code.claude.com/docs/en/agent-view.md |
| States: Working, Needs input, Idle, Completed, Failed, Stopped | "Needs input" means the session is stuck until a person answers | https://code.claude.com/docs/en/agent-view.md |
| A background session that works in a worktree commits, pushes its own branch (never `main`) and opens a draft pull request when done | Deleting a session in agent view (see Words) removes the worktree it made, so commit first | https://code.claude.com/docs/en/agent-view.md |
| The supervisor keeps sessions running after the terminal closes | Idle sessions are stopped after about an hour unless pinned (see Words); the conversation stays on disk | https://code.claude.com/docs/en/agent-view.md |
| Notifications fire when a session needs input, finishes or fails (the `Notification` hook) | A shut-down or restarted Mac stops all sessions | https://code.claude.com/docs/en/agent-view.md |
| Background sessions read settings from the folder they run in | The docs call agent view an early "research preview" that may change. Ten sessions use quota "roughly ten times as fast" as one | https://code.claude.com/docs/en/agent-view.md |

## Permissions

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| Rules in `allow`, `ask` and `deny` lists; order is deny, then ask, then allow, first match wins | An action no rule matches can still run, depending on the mode | https://code.claude.com/docs/en/permissions.md |
| A deny from any settings level cannot be overridden by another level or by `--allowedTools` | Lists from all levels are merged, so an extra allow elsewhere still applies unless `allowManagedPermissionRulesOnly` (a setting that ignores allow rules from all but managed settings) is set | https://code.claude.com/docs/en/permissions.md |
| `Read(path)` and `Edit(path)` deny rules block Claude's own file tools for a folder | Applied "best-effort" to Claude's search tools (Grep and Glob); a shell `cat` is checked only for commands Claude Code recognises | https://code.claude.com/docs/en/permissions.md |
| `Agent(name)` deny rules choose which helpers Claude may start | Not a rule about other sessions | https://code.claude.com/docs/en/permissions.md |
| Modes include `dontAsk` (denies anything that would prompt) and `bypassPermissions`; `permissions.denyInsteadOfPrompting` denies instead of waiting | `bypassPermissions` skips prompts, including for writes to `.git` and `.claude` | https://code.claude.com/docs/en/permissions.md |
| `permissions.disableBypassPermissionsMode` and `disableAutoMode` can switch those modes off | Any scope can set them; they are strongest in managed settings | https://code.claude.com/docs/en/permissions.md |
| `permissions.blockReadsOutsideWorkingDirectories: true` makes file tools refuse paths outside the working folders in every mode | Needs Claude Code v2.1.257 or later | https://code.claude.com/docs/en/settings.md |
| `crossSessionInbound` can refuse messages from other sessions of the same user | Documented as a settings key; not tested by us | https://code.claude.com/docs/en/settings.md |
| Managed settings sit above every other level. Mac file: `/Library/Application Support/ClaudeCode/managed-settings.json` | One file for the whole machine (and the file is not there by default), so it cannot be aimed at one site | https://code.claude.com/docs/en/managed-settings.md |

## Sandbox

| What it gives | Its limit | Source URL |
| --- | --- | --- |
| On macOS (using Apple's built-in sandbox, Seatbelt), shell commands can write only to the working folder and a temp folder, and reach only allowed websites | Off until turned on with `/sandbox`. "Bash sandboxing isn't a security boundary" (Bash is Claude's shell tool) | https://code.claude.com/docs/en/sandboxing.md |
| Hides common credential folders (`~/.ssh`, `~/.aws`, Google Cloud, Azure and others) from shell commands (the docs say this needs Claude Code v2.1.341 or later) | Reads are otherwise broad: "commands can read most of your files". Environment variables, Keychain and GitHub CLI and git-over-HTTPS credentials stay readable | https://code.claude.com/docs/en/sandbox-reference.md |
| A network allow-list of domains; for hosts not on it, the permission mode decides | The check is by host name, which leaves room for domain fronting (hiding the real target) | https://code.claude.com/docs/en/sandbox-reference.md |
| Helpers started by the session use the same sandbox | Claude's file tools, web-fetch tool, hooks and local tool servers run outside it | https://code.claude.com/docs/en/sandbox-reference.md |
| `permissions.blockReadsOutsideWorkingDirectories` also limits what sandboxed commands read in the home folder | Some reads Git and Claude Code need stay allowed | https://code.claude.com/docs/en/sandbox-reference.md |
| With `dontAsk` mode a new host is blocked and an unsandboxed rerun is denied | In `auto` mode a checking model decides; in `bypassPermissions` hosts connect with no prompt | https://code.claude.com/docs/en/sandbox-reference.md |
| Writes to `.claude` settings files, `.mcp.json` (the project's tool-server list), `.git/hooks` (git's hook scripts) and `.git/config` can fail inside it | `git commit` inside the sandbox can fail if `.git` writes are blocked | https://code.claude.com/docs/en/sandbox-reference.md |

## Where we need our own code

The Agent Factory brief says: a plugin that takes items and completes them in walled-off sites, many sites on one machine, with the rules for every site built in. The six decisions (in `design/decisions/`) add the wall between sites, a first test run (called milestone 1) and the work loop. Each row below is a need that the 8 features above do not cover.

| What the plugin needs | Which feature falls short | Why |
| --- | --- | --- |
| A GitHub token per site, limited to that site's repos, handed to that site only | Config folders | The config folder separates Claude's login, not GitHub, git or ssh logins. The token has to be created, stored and passed in per site by us |
| A Claude login (or API key) per site, set up once | Config folders | A new config folder starts logged out, so someone must sign in or pass a key for each site |
| Machine-wide rules that apply to a site and not to the others | Permissions (managed settings) | Managed settings are one file for the whole Mac. Per-site rules need per-site settings files that we write |
| Per-site deny rules for every other site's folders, written when a site is made | Permissions | Deny rules exist, but nothing writes them for a new site and keeps them current |
| Proof that the wall holds: a site cannot read, write or message another site | Sandbox, Permissions, Config folders | Each covers part (shell, Claude's file tools, login). Nothing tests the whole wall, and the cross-site read test is still open |
| Stopping sites messaging each other | Permissions (`crossSessionInbound`) | The setting exists, but whether it fully blocks a hostile or mistaken site is untested, and the earlier "deny SendMessage and ListAgents" claim is not in the docs |
| Starting, stopping and listing sites (one `CLAUDE_CONFIG_DIR` and one set of background sessions per site) | Config folders, Background sessions | Claude Code has no "site" idea; something has to create the folder, start the supervisor and name the sessions per site |
| Taking an item from the site's board and giving it to a session | Background sessions | `claude --bg` runs a prompt we give it. Reading the board, choosing the next item and handing it over is ours |
| A claim on an item so two sessions never take the same one; one item in progress at a time | Background sessions, Agents | Claude Code does not know about boards or claims. Eoin's decision on the stand-in factory (a temporary setup that builds the first part of the plugin) sets 1 in progress |
| Work state that survives a dead session (the board plus a proof folder, not the chat) | Background sessions | Sessions stop when the Mac shuts down and idle ones are stopped; the chat is not a record of the work |
| Site recipe: a site's own words, kinds of work and rules added to the built-in core without changing it | Plugins, Skills | Plugins and skills load as-is. Layering a per-site recipe over a fixed core, and checking it, is ours |
| Keeping the personal CLAUDE.md of the installer out of a site | Config folders | The docs do not say that a new config folder loads no personal CLAUDE.md, so we must check and enforce it |
| Proof that an item is done, checked by a different session than the builder | Skills, Hooks, Agents | A skill is advice and the end-of-turn hooks cannot be made to fail closed, so a "done" gate cannot rest on them. The check has to be outside the builder, such as GitHub's own rules |
| A merge only when proof exists (no merge without proof) | Hooks, Permissions | Hooks and rules act on Claude's actions, not on GitHub. The gate belongs where the action happens: GitHub branch rules and the token's rights |
| The work loop (ideas, then scheduled items, then the factory, then results shown back) | none of the 8 | Nothing in Claude Code carries items between those stages. The decision `2026-12-12-factory-vs-design-split` puts the loop in Eoin's own Claude setup, not the factory. The plugin's part is only the factory step: take a scheduled item, build it, hand the result back |
| Preparing items from decided ideas, and a check that an item has what it needs before it moves to Ready (the board column for items cleared to build) | Skills, Background sessions | These can run the steps, but the rules for "ready" and moving cards on the board are ours |
| A test site and a dummy item that flows from the board to a merged pull request (milestone 1, the first test run) | none of the 8 | The `factory-test-site` repo and its token are for Eoin to create; the flow itself is the proof we write |
| Docs people can follow: visual, how-to, no tribal knowledge | none of the 8 | Claude Code documents itself, not our plugin |
| Cost and quota control for many sessions at once | Background sessions | Each session uses subscription quota on its own; limits across sites are ours to set |
| An unattended session that never stops to wait on a person | Background sessions, Permissions | "Needs input" holds a session. `dontAsk` and `denyInsteadOfPrompting` help, but parking a step and moving on is our logic |
| A plugin name that does not collide with other products | Plugins | The plugin checker reports `claude-` and `anthropic-` names as errors and `init` and `tag` refuse them, though Claude Code still loads such a plugin. "Agent Factory" collision is an open naming decision |
