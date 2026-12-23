#!/usr/bin/env bash
# Live recovery tests on a lab org: tests/factory/recovery_live.sh <org> [check ...]
# They run the real loop on this Mac against the org's real board, with the live settings, and take about an hour and a half.
# What each check does, what it needs and what it leaves: tests/factory/recovery_live.py. Never run by CI or by tests/run-all.sh.
set -u
if [ "${CI:-}" = true ]; then echo "SKIP recovery_live: it needs a lab org, a Mac and an hour and a half"; exit 0; fi
cd "$(dirname "$0")/../.."
exec caffeinate -i python3 -I tests/factory/recovery_live.py "$@"
