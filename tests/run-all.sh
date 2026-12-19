#!/usr/bin/env bash
# Run every tests/test_*.sh (and test_01_dashboard.py) in parallel, one line per test, one summary.
# usage: tests/run-all.sh [--noclaude] [--live] [-j N] [pattern]
#   --noclaude  PATH = a folder this script builds (python3 + cc symlinks only) + /usr/bin:/bin:/usr/sbin:/sbin,
#               so there is no `claude` on PATH (tests that need the stub build their own).
#   --live      also run the live tests (marked "# LIVE-TEST"; they touch the real factory home), serially, after the rest.
#   -j N        parallel jobs (default: CPU count, at most 6).   pattern: only tests whose file name contains it.
# Each run has its own temp folder (mktemp), so two run-alls at once share no path. Every test's full log is kept there.
# Exit 0 only if every test ran, exited 0, printed no FAIL line and printed at least one ok line (or SKIP and nothing else).
# A test that cannot run (no result, timeout, no ok lines) is a FAIL, never an ok. Per-test limit: RUNALL_TIMEOUT s (default 1200).
set -u
SELF="$(cd "$(dirname "$0")" && pwd -P)/$(basename "$0")"
ROOT="$(cd "$(dirname "$SELF")/.." && pwd -P)"

if [ "${1:-}" = --one ]; then  # internal: run one test, write its result file
  name="$2"; RES="$RUN/res/$name"; log="$RUN/logs/$name.log"
  case "$name" in *.py) cmd=("$PYBIN" "$ROOT/tests/$name");; *) cmd=(bash "$ROOT/tests/$name");; esac
  t0=$(date +%s)
  ( cd "$ROOT" && exec "${cmd[@]}" ) >"$log" 2>&1 </dev/null &
  pid=$!
  ( sleep "${RUNALL_TIMEOUT:-1200}"; kill -0 "$pid" 2>/dev/null || exit 0; : > "$RES.timeout"; kill -TERM "$pid" 2>/dev/null; sleep 3; kill -KILL "$pid" 2>/dev/null ) >/dev/null 2>&1 &
  wd=$!
  wait "$pid"; rc=$?
  pkill -P "$wd" 2>/dev/null; kill "$wd" 2>/dev/null; wait "$wd" 2>/dev/null
  secs=$(( $(date +%s) - t0 ))
  nok=$(grep -cE '^(ok|PASS) ' "$log"); nfail=$(grep -cE '^(FAIL|not ok)' "$log")
  status=PASS; note=""
  if [ -e "$RES.timeout" ]; then status=FAIL; note="timed out"
  elif [ "$rc" != 0 ]; then status=FAIL; note="exit $rc"
  elif [ "$nfail" != 0 ]; then status=FAIL; note="prints FAIL"
  elif [ "$nok" = 0 ]; then
    if grep -q '^SKIP' "$log"; then status=SKIP; note="$(grep -m1 '^SKIP' "$log")"; else status=FAIL; note="no ok line (nothing was checked)"; fi
  fi
  printf '%s %s %s %s %s %s\n' "$status" "$nok" "$nfail" "$secs" "$name" "$note" > "$RES"
  printf '%-4s %-30s ok %3d  FAIL %2d  %4ds  %s\n' "$status" "$name" "$nok" "$nfail" "$secs" "$note"
  exit 0
fi

JOBS=""; NOCLAUDE=0; LIVE=0; PATTERN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --noclaude) NOCLAUDE=1;; --live) LIVE=1;;
    -j) JOBS="${2:-}"; shift;;
    -j*) JOBS="${1#-j}";;
    -h|--help) sed -n 2,9p "$SELF"; exit 0;;
    -*) echo "run-all: unknown option $1" >&2; exit 2;;
    *) PATTERN="$1";;
  esac; shift
done
# Machine limit (not an item cap): at most 2 full suites at once on one Mac. More starve each other;
# seven at once stalled every PR for about 18 h (2026-12-18). Warn only; a third suite still runs.
full_suites() {  # pids of other full run-all suites (a function: bash 3.2 can't parse case inside $(...))
  pgrep -f 'tests/run-all\.sh' 2>/dev/null | while read -r p; do
    [ "$p" = $$ ] && continue; c=$(ps -o command= -p "$p" 2>/dev/null) || continue
    pc=$(ps -o command= -p "$(ps -o ppid= -p "$p" | tr -d ' ')" 2>/dev/null)
    case "$pc" in *"bash -c"*|*"zsh -c"*) ;; *run-all.sh*) continue;; esac  # a suite's own subshells and workers
    case "$c" in *" --one"*|*"bash -c"*|*"zsh -c"*) ;; *run-all.sh*) echo "$p";; esac
  done
}
others=$(full_suites | wc -l | tr -d ' ')
if [ -z "$PATTERN" ] && [ "${others:-0}" -ge 2 ]; then
  echo "run-all: WARNING: $others other full test suites are running on this machine; at most 2 at once (docs/working-rules.md). This one may be slow." >&2
fi

if [ -z "$JOBS" ]; then
  JOBS="$(sysctl -n hw.ncpu 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)"
  [ "$JOBS" -gt 6 ] 2>/dev/null && JOBS=6
fi
case "$JOBS" in ''|*[!0-9]*|0) echo "run-all: -j needs a positive number" >&2; exit 2;; esac

RUN="$(mktemp -d "${TMPDIR:-/tmp}/factory-runall.XXXXXX")" && RUN="$(cd "$RUN" && pwd -P)" || { echo "run-all: cannot make a temp dir" >&2; exit 1; }
mkdir -p "$RUN/res" "$RUN/logs" || exit 1
PYBIN="$(command -v python3)" || { echo "run-all: no python3" >&2; exit 1; }
if [ "$NOCLAUDE" = 1 ]; then
  mkdir -p "$RUN/nobin"; ln -s "$PYBIN" "$RUN/nobin/python3"
  CC="$(command -v cc)" && ln -s "$CC" "$RUN/nobin/cc"
  export PATH="$RUN/nobin:/usr/bin:/bin:/usr/sbin:/sbin"
  if command -v claude >/dev/null 2>&1; then echo "run-all: claude is still on PATH ($(command -v claude)); refusing" >&2; exit 1; fi
fi
export RUN ROOT PYBIN

ALL=(); LIVEL=()
for f in "$ROOT"/tests/test_*.sh "$ROOT"/tests/test_*.py; do
  [ -e "$f" ] || continue; n="$(basename "$f")"
  case "$n" in *"$PATTERN"*) ;; *) continue;; esac
  if grep -q '^# LIVE-TEST' "$f"; then LIVEL+=("$n"); else ALL+=("$n"); fi
done
[ $(( ${#ALL[@]} + ${#LIVEL[@]} )) -gt 0 ] || { echo "run-all: no test matches '$PATTERN'"; exit 1; }
[ "$LIVE" = 1 ] || [ ${#LIVEL[@]} = 0 ] || echo "skipped (live, use --live): ${LIVEL[*]}"
# the known slow ones first, so the parallel run does not end waiting on one of them started last
ORDER=(); for slow in test_18c test_11_ test_11c test_21 test_18b test_18_ test_10 test_06 test_09; do
  for n in ${ALL[@]+"${ALL[@]}"}; do case "$n" in "$slow"*) ORDER+=("$n");; esac; done; done
for n in ${ALL[@]+"${ALL[@]}"}; do case " ${ORDER[*]+"${ORDER[*]}"} " in *" $n "*) ;; *) ORDER+=("$n");; esac; done
ALL=(${ORDER[@]+"${ORDER[@]}"})
WANT=("${ALL[@]+"${ALL[@]}"}"); [ "$LIVE" = 1 ] && WANT+=("${LIVEL[@]+"${LIVEL[@]}"}")

T0=$(date +%s)
echo "run-all: ${#WANT[@]} tests, -j $JOBS$([ "$NOCLAUDE" = 1 ] && echo ', no claude on PATH'), logs in $RUN/logs"
[ ${#ALL[@]} = 0 ] || printf '%s\n' "${ALL[@]}" | xargs -P "$JOBS" -n 1 bash "$SELF" --one
if [ "$LIVE" = 1 ]; then for n in ${LIVEL[@]+"${LIVEL[@]}"}; do bash "$SELF" --one "$n"; done; fi
WALL=$(( $(date +%s) - T0 ))

tests=0; ok=0; fail=0; failed=0; skipped=0; bad=()
for n in "${WANT[@]}"; do
  tests=$((tests + 1))
  if [ -s "$RUN/res/$n" ]; then read -r st nok nfail secs _ < "$RUN/res/$n"; else st=FAIL; nok=0; nfail=0; echo "FAIL $n: no result (the runner could not run it)"; fi
  ok=$((ok + nok)); fail=$((fail + nfail))
  case "$st" in PASS) ;; SKIP) skipped=$((skipped + 1));; *) failed=$((failed + 1)); bad+=("$n");; esac
done
echo "----"
echo "tests $tests  failed $failed  skipped $skipped  ok-lines $ok  FAIL-lines $fail  wall ${WALL}s"
for n in ${bad[@]+"${bad[@]}"}; do
  echo "FAILED: $n  log: $RUN/logs/$n.log"
  # Show each FAIL line with the output just before it, so a CI run says what broke (its temp logs are gone after).
  grep -n -B15 '^FAIL ' "$RUN/logs/$n.log" 2>/dev/null | tail -n 120 | sed 's/^/  | /'
done
[ "$failed" = 0 ]
