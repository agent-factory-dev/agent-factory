#!/usr/bin/env bash
# v1 claim, lease and heartbeat (delivery/claim.py, delivery/stages/claim.py): runs tests/factory/test_claim.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_claim.py
