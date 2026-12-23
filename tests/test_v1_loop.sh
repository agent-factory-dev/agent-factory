#!/usr/bin/env bash
# v1 loop (control/loop.py, site.py, service.py, their commands, the launchd plist): runs tests/factory/test_loop.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_loop.py
