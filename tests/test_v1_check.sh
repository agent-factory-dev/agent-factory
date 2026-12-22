#!/usr/bin/env bash
# v1 check stage (lib/v1/delivery/stages/check.py, agents/v1/checker.md): runs tests/v1/test_check.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_check.py
