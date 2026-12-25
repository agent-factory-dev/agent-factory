#!/usr/bin/env bash
# v1 Discord alerts and the daily digest (reports/stages/alerts.py, reports/digest.py): runs tests/factory/test_alerts.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_alerts.py
