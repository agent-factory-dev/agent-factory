#!/usr/bin/env bash
# The owner's skills /braindump and /rethink, `factory idea search|show`, `factory drop` and the rethink stage: runs tests/factory/test_skills.py as a script. No model is called.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_skills.py
