#!/usr/bin/env bash
# v1 check stage (delivery/stages/check.py, agents/roles/checker.md): runs tests/factory/test_check.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_check.py
