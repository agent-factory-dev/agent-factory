#!/usr/bin/env bash
# `factory ticket file` (lib/v1/delivery/cmd/ticket.py): runs tests/v1/test_ticket.py as a script.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_ticket.py
