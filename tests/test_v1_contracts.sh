#!/usr/bin/env bash
# v1 pipeline contracts (control/contracts.py, pipeline.py, delivery/runner.py, docs/pipeline.md): runs tests/factory/test_contracts.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_contracts.py
