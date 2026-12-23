#!/usr/bin/env bash
# v1 skeleton (bin/factory, control/cli.py, status.py, events.py, pipeline.py): runs tests/factory/test_skeleton.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_skeleton.py
