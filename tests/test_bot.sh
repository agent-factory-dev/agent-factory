#!/usr/bin/env bash
# v1 Discord buttons (reports/buttons.py, reports/stages/bot.py, bot/gateway.py): runs tests/factory/test_bot.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_bot.py
