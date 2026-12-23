#!/usr/bin/env bash
# v1 readiness (delivery/readiness.py, its command and its stage) against the fake GitHub: runs tests/factory/test_readiness.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_readiness.py
