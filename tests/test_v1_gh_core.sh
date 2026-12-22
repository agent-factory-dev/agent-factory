#!/usr/bin/env bash
# v1 GitHub core (lib/v1/github/core.py, issues.py, pulls.py) against the fake in tests/v1/fakegh: runs tests/v1/test_gh_core.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_gh_core.py
