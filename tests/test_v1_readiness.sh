#!/usr/bin/env bash
# v1 readiness (lib/v1/delivery/readiness.py, its command and its stage) against the fake GitHub: runs tests/v1/test_readiness.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_readiness.py
