#!/usr/bin/env bash
# v1 telemetry (lib/v1/reports/telemetry.py, `factory summary`, the weekly stage) on fake runs: runs tests/v1/test_telemetry.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_telemetry.py
