#!/usr/bin/env bash
# v1 Status moves (control/status.py) on the in-memory fake and on the real field client (github/client.py): runs tests/factory/test_status.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_status.py
