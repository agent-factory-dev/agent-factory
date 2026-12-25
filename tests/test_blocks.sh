#!/usr/bin/env bash
# Timers and Blocked items (control/stages/timeouts.py, control/blocks.py): runs tests/factory/test_blocks.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_blocks.py
