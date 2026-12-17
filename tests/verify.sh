#!/usr/bin/env bash
# One command for builders: run-all with claude-less PATH and without (in parallel), ruff check, ruff format --check
# (including the bin/ scripts, which have no .py name) -> one summary with the total wall time. Paste the summary in the reply.
# usage: tests/verify.sh [-j N]   (N = jobs per run-all; default 5, so the two runs together use about the CPUs)
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"; cd "$ROOT" || exit 1
J=5; [ "${1:-}" = -j ] && J="${2:-5}"
# test folders an earlier killed run left in the gitignored .test-areas/ (tests/tmpdir.sh): only those over an hour
# old, so a test running now keeps its own
if [ -d "$ROOT/.test-areas" ] && [ ! -L "$ROOT/.test-areas" ]; then
  find "$ROOT/.test-areas" -mindepth 1 -maxdepth 1 -mmin +60 -exec chmod -R u+w {} + -exec rm -rf {} + 2>/dev/null
fi
OUT="$(mktemp -d "${TMPDIR:-/tmp}/factory-verify.XXXXXX")" || { echo "verify: no temp dir"; exit 1; }
T0=$(date +%s)
tests/run-all.sh -j "$J" > "$OUT/with.txt" 2>&1 & P1=$!
tests/run-all.sh --noclaude -j "$J" > "$OUT/noclaude.txt" 2>&1 & P2=$!
if command -v ruff >/dev/null 2>&1; then RUFF=(ruff); else RUFF=(uvx --offline ruff); fi
PYS=(); for f in bin/*; do [ -f "$f" ] && head -1 "$f" | grep -q '^#!.*python' && PYS+=("$f"); done
"${RUFF[@]}" check . "${PYS[@]}" > "$OUT/ruff-check.txt" 2>&1; R1=$?
"${RUFF[@]}" format --check . "${PYS[@]}" > "$OUT/ruff-format.txt" 2>&1; R2=$?
wait $P1; E1=$?; wait $P2; E2=$?
WALL=$(( $(date +%s) - T0 ))
st() { [ "$1" = 0 ] && echo PASS || echo FAIL; }
echo "==== verify summary ===="
echo "run-all (claude as installed): $(st $E1)   $(grep '^tests ' "$OUT/with.txt")"
echo "run-all --noclaude:            $(st $E2)   $(grep '^tests ' "$OUT/noclaude.txt")"
echo "ruff check:                    $(st $R1)   $(tail -1 "$OUT/ruff-check.txt")"
echo "ruff format --check:           $(st $R2)   $(tail -1 "$OUT/ruff-format.txt")"
grep -h '^FAILED' "$OUT/with.txt" "$OUT/noclaude.txt"
echo "total wall time: ${WALL}s ($((WALL / 60)) min $((WALL % 60)) s)   outputs: $OUT"
[ $E1 = 0 ] && [ $E2 = 0 ] && [ $R1 = 0 ] && [ $R2 = 0 ]
