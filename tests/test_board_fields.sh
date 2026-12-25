#!/usr/bin/env bash
# v1 board build: project, Status, fields, issue types (setup/boardbuild/fields.py, setup/cmd/board.py) against the fake: runs tests/factory/test_board_fields.py.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_board_fields.py
