#!/usr/bin/env bash
# Removes the test folders an earlier killed run left in <worktree>/.test-areas/ (tests/tmpdir.sh). A folder whose
# `pid` file names a live process is a test running now: left alone. Any other is removed only if over an hour old.
# usage: tests/sweep-test-areas.sh [root]   (root: the worktree; default this one)
set -u
ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd -P)}"
A="$ROOT/.test-areas"
[ -d "$A" ] && [ ! -L "$A" ] || exit 0
for d in "$A"/run.*; do
  [ -d "$d" ] && [ ! -L "$d" ] || continue
  pid=""; [ -f "$d/pid" ] && read -r pid < "$d/pid" 2>/dev/null
  case "$pid" in ''|*[!0-9]*) pid="" ;; esac
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && continue
  [ -n "$(find "$d" -maxdepth 0 -mmin +60 2>/dev/null)" ] || continue
  chmod -R u+w "$d" 2>/dev/null; rm -rf "${d:?}"
done
