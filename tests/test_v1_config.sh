#!/usr/bin/env bash
# v1 config (lib/v1/control/config.py, config-schema.yaml, tools/lint_hardcoded.py): runs tests/v1/test_config.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_config.py
