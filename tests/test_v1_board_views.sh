#!/usr/bin/env bash
# v1 board build: views, issue forms, form-check workflow and `board check` (lib/v1/setup/boardbuild/views.py, forms.py) against the fake: runs tests/v1/test_board_views.py.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_board_views.py
