#!/usr/bin/env bash
# v1 Research tickets (delivery/stages/build.py, _research.py, agents/roles/researcher.md): runs tests/factory/test_research.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_research.py
