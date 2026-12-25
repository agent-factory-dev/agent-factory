#!/usr/bin/env bash
# v1 human card moves (control/stages/moves.py) against the fake: runs tests/factory/test_moves.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_moves.py
