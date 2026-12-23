#!/usr/bin/env bash
# v1 telemetry (reports/telemetry.py, `factory summary`, the weekly stage) on fake runs: runs tests/factory/test_telemetry.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_telemetry.py
