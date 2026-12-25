#!/usr/bin/env bash
# v1 installer (setup/install.py, setup/cmd/install.py, docs/install.md) against the fake GitHub: runs tests/factory/test_install.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_install.py
