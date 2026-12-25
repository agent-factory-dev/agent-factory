#!/usr/bin/env bash
# v1 GitHub core (github/core.py, issues.py, pulls.py) against the fake in tests/factory/fakegh: runs tests/factory/test_gh_core.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_gh_core.py
