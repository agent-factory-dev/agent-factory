# factory-bot

The Discord bot for the Agent Factory. One bot per account, one process for every area. It is a separate uv project: `discord.py` lives here, the plugin's `lib/` and `bin/` stay stdlib-only.

## Set it up once

```sh
mkdir ~/Projects/<account>/.factory-bot   # the bot home for this account (or skip: ~/.agent-factory/bot/)
factory-bot setup                         # prints the clicks below, then asks for the token (hidden)
factory-bot run                           # leave it running
```

1. Open discord.com/developers/applications
2. New Application, name it, Create
3. Bot (left menu)
4. Reset Token, Yes, Copy
5. Message Content Intent: on, Save Changes
6. Paste the token at the hidden prompt of `factory-bot setup`
7. Open the invite link it prints, pick the server, Authorize

`factory-bot invite` prints the link again.

- `setup --guild <id> --owner <id>` are optional. Without them the bot uses the one server it has joined (none: it logs the invite link and waits; more than one: it refuses) and that server's owner. It saves what it found in `bot.json`.
- No terminal for the hidden prompt? `setup` says so and prints the one command to run yourself.
- Moving from the prototype: `factory-bot import <old discord-bot.json>`. The old file stays.

## Where things are

| Thing | Where |
| --- | --- |
| Bot home | nearest `.factory-bot/` above the area, else `FACTORY_BOT_HOME`, else `~/.agent-factory/bot/` |
| Token, server, owner | `<bot home>/bot.json` (mode 600) |
| Areas | `<bot home>/areas.json` (paths only) |
| Asks and answers | `<bot home>/asks/` |
| An area's channel | `<area>/.factory/discord.json` (`guild`, `channel`, `board`; no secrets) |
| Alerts to post | `<area>/.factory/outbox/*.json`, archived to `outbox/sent/` |

## Each loop (every 30 s)

1. For each area: make `#<folder name>` under the category "factory" if there is none (a channel with that name is reused, never duplicated), post and pin the board.
2. Post the area's outbox. Edit the board with the area's status.
3. Open a thread for each held item (buttons for its yes-no and choice questions; replies are saved as data).
4. Post new asks with an @mention of the owner.

## Asks

`<bot home>/asks/<id>.json`: `{"id", "text", "kind": "yes-no"|"choice", "options": [...], "area": optional path}`. No area: it goes to `#factory`. The owner's tap writes `asks/<id>.answer.json` (`id`, `choice`, `at`, `user`; mode 600) and the buttons switch off. Anyone else gets "Only the owner can answer." An option that looks like approve, merge, drop, run or ship is shown as plain text, with no buttons.

## The v1 loop

`factory run` does not use `factory-bot run`. It uses this bot home's `bot.json` (token, server, owner) and holds its own connection with `gateway.py`, which needs only the standard library. Both may run at once: each ignores the other's buttons. What the buttons do: `docs/v1/README.md`.

## Test

```sh
uv run --project bot pytest -q
```

A fake Discord drives the tests. Nothing here touches the network.
