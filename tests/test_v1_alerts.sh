#!/usr/bin/env bash
# v1 Discord alerts and the daily digest (lib/v1/reports/stages/alerts.py, lib/v1/reports/digest.py): runs tests/v1/test_alerts.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_alerts.py
