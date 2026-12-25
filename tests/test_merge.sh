#!/usr/bin/env bash
# v1 ci and merge stages (delivery/stages/ci.py, merge.py) against the fake GitHub: runs tests/factory/test_merge.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_merge.py
