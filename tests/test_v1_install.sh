#!/usr/bin/env bash
# v1 installer (lib/v1/setup/install.py, lib/v1/setup/cmd/install.py, docs/v1/install.md) against the fake GitHub: runs tests/v1/test_install.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_install.py
