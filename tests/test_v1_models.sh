#!/usr/bin/env bash
# v1 models per role (lib/v1/delivery/models.py and the model rule of tools/lint_hardcoded.py): runs tests/v1/test_models.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_models.py
