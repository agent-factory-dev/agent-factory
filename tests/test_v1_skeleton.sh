#!/usr/bin/env bash
# v1 skeleton (bin/factory, lib/v1/control/cli.py, status.py, events.py, pipeline.py): runs tests/v1/test_skeleton.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_skeleton.py
