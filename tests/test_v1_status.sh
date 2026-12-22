#!/usr/bin/env bash
# v1 Status moves (lib/v1/control/status.py) on the in-memory fake and on the real field client (lib/v1/github/client.py): runs tests/v1/test_status.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_status.py
