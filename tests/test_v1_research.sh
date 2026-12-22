#!/usr/bin/env bash
# v1 Research tickets (lib/v1/delivery/stages/build.py, _research.py, agents/v1/researcher.md): runs tests/v1/test_research.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_research.py
