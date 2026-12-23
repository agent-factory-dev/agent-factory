#!/usr/bin/env bash
# `factory ticket file` (delivery/cmd/ticket.py): runs tests/factory/test_ticket.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_ticket.py
