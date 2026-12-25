#!/usr/bin/env bash
# v1 models per role (delivery/models.py and the model rule of tools/lint_hardcoded.py): runs tests/factory/test_models.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_models.py
