#!/usr/bin/env bash
# v1 human card moves (lib/v1/control/stages/moves.py) against the fake: runs tests/v1/test_moves.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_moves.py
