#!/usr/bin/env bash
# The removal page (docs/uninstall.md) against what the installer makes: runs tests/factory/test_uninstall_doc.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_uninstall_doc.py
