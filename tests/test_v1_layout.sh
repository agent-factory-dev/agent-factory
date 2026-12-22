#!/usr/bin/env bash
# The six folders of lib/v1/ and what the core may import: runs tests/v1/test_layout.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_layout.py
