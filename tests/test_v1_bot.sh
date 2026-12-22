#!/usr/bin/env bash
# v1 Discord buttons (lib/v1/reports/buttons.py, lib/v1/reports/stages/bot.py, bot/gateway.py): runs tests/v1/test_bot.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_bot.py
