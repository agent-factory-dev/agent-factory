#!/usr/bin/env bash
# v1 ontology (core/ontology-v1/, control/ontology.py): runs tests/factory/test_ontology.py as a script. Standard library only.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/factory/test_ontology.py
