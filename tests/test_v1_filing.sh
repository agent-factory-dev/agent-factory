#!/usr/bin/env bash
# v1 filing (lib/v1/ideas/filing.py, the drop folder, `factory idea` and `factory dump`): runs tests/v1/test_filing.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_filing.py
