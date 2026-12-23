# bot/

The Discord bot of the v1 loop: it posts the alerts and the daily digest, and hears the buttons. It runs inside `factory run`, not as a program of its own, and needs only the standard library. What it posts and what the buttons do: [docs/v1/README.md](../docs/v1/README.md).

| File | What it does |
|---|---|
| `gateway.py` | Holds the outbound connection to Discord on which button presses arrive |
| `core.py` | Reads and writes the bot's settings; makes text safe to post |
| `cli.py` | `factory-bot setup` and `factory-bot invite` |

## Set it up once

```sh
bin/factory-bot setup --guild <server ID> --owner <your user ID>
```

It prints these steps, asks for the token (hidden) and ends with the invite link:

1. Open discord.com/developers/applications
2. New Application, name it, Create
3. Bot (left menu)
4. Reset Token, Yes, Copy
5. Paste the token at the hidden prompt
6. Open the invite link it prints, pick the server, Authorize

`bin/factory-bot invite` prints the link again. `setup --replace` makes the settings again, for example with a new token.

The settings are in `bot.json` (token, server, owner; mode 600) in the bot home: `FACTORY_BOT_HOME`, else `~/.agent-factory/bot/`. The loop as a service looks only in `~/.agent-factory/bot/`, which may be a link.

Tests: `tests/run-all.sh --noclaude factory_bot` and `tests/run-all.sh --noclaude v1_bot`. Nothing in them touches Discord.
