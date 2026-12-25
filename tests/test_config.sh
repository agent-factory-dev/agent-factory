#!/usr/bin/env bash
# v1 config (control/config.py, config-schema.yaml, tools/lint_hardcoded.py): runs tests/factory/test_config.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_config.py
