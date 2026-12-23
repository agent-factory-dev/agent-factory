#!/usr/bin/env bash
# v1 shaping stage and Ready gate (ideas/stages/shaping.py, delivery/gate.py): runs tests/factory/test_shaping.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_shaping.py
