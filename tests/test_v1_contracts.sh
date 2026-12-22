#!/usr/bin/env bash
# v1 pipeline contracts (lib/v1/control/contracts.py, pipeline.py, lib/v1/delivery/runner.py, docs/v1/pipeline.md): runs tests/v1/test_contracts.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_contracts.py
