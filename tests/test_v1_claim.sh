#!/usr/bin/env bash
# v1 claim, lease and heartbeat (lib/v1/delivery/claim.py, lib/v1/delivery/stages/claim.py): runs tests/v1/test_claim.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_claim.py
