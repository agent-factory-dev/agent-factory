#!/usr/bin/env bash
# Triage (ideas/triage.py, ideas/stages/triage.py, ideas/cmd/triage.py): runs tests/factory/test_triage.py as a script. No model is called.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_triage.py
