#!/usr/bin/env bash
# v1 GitHub projects, fields, views, types, sub-issues, dependencies (lib/v1/github/projects.py, fields.py, hierarchy.py) against the fake: runs tests/v1/test_gh_projects.py.
set -u
cd "$(dirname "$0")/.."
exec python3 -I tests/v1/test_gh_projects.py
