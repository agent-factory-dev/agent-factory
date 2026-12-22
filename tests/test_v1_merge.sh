#!/usr/bin/env bash
# v1 ci and merge stages (lib/v1/delivery/stages/ci.py, merge.py) against the fake GitHub: runs tests/v1/test_merge.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_merge.py
