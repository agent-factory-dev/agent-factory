#!/usr/bin/env bash
# Filing (ideas/filing.py, the drop folder, `factory idea` and `factory dump`): runs tests/factory/test_filing.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_filing.py
