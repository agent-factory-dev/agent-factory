#!/usr/bin/env bash
# The six folders of the factory's code and what the core may import: runs tests/factory/test_layout.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_layout.py
