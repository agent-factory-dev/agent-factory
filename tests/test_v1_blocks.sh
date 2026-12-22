#!/usr/bin/env bash
# v1 timers and Blocked items (lib/v1/control/stages/timeouts.py, lib/v1/control/blocks.py): runs tests/v1/test_blocks.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_blocks.py
