#!/usr/bin/env bash
# v1 shaping stage and Ready gate (lib/v1/ideas/stages/shaping.py, lib/v1/delivery/gate.py): runs tests/v1/test_shaping.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_shaping.py
