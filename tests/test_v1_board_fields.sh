#!/usr/bin/env bash
# v1 board build: project, Status, fields, issue types (lib/v1/setup/boardbuild/fields.py, lib/v1/setup/cmd/board.py) against the fake: runs tests/v1/test_board_fields.py.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_board_fields.py
