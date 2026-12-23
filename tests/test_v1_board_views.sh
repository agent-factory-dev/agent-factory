#!/usr/bin/env bash
# v1 board build: views, issue forms, form-check workflow and `board check` (setup/boardbuild/views.py, forms.py) against the fake: runs tests/factory/test_board_views.py.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_board_views.py
