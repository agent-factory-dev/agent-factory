#!/usr/bin/env bash
# v1 build stage and session runner (delivery/stages/build.py, delivery/session.py): runs tests/factory/test_build.py as a script.
set -u
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "SKIP v1 build: it needs sandbox-exec (macOS)"; exit 0; }
. tests/tmpdir.sh  # an area may not sit in the per-user temp folder
python3 -I tests/factory/test_build.py
