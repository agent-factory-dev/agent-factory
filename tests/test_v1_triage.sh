#!/usr/bin/env bash
# v1 triage (lib/v1/triage.py, lib/v1/stages/triage.py, lib/v1/cmd/triage.py): runs tests/v1/test_triage.py as a script. No model is called.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_triage.py
