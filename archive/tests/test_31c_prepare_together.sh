#!/usr/bin/env bash
# test_31 and test_31b at the same time: both make factory-prepare-* staging clones in the one per-user temp folder, so
# neither may fail on, or remove, a clone that is not its own. Whether their clones overlap depends on timing, so a
# stand-in clone is also held there for the whole run: a test that wants no factory-prepare-* there, or clears them all, always fails.
set -u
cd "$(dirname "$0")/.."
UT="$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null)"
[ -n "$UT" ] || { echo "SKIP: no per-user temp folder (macOS only)"; exit 0; }
L="$(mktemp -d "${TMPDIR:-/tmp}/factory-together.XXXXXX")" && HELD="$(mktemp -d "${UT%/}/factory-prepare-held.XXXXXX")" || { echo "FAIL no temp dir"; exit 1; }
trap 'rm -rf "${L:?}" "${HELD:?}"' EXIT
trap 'tail -n 25 "$L/31" "$L/31b"; exit 1' TERM  # run-all.sh's time limit: show where each one was
mkdir "$HELD/src" && echo held > "$HELD/src/file"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

bash tests/test_31_prepare.sh > "$L/31" 2>&1 & p31=$!
bash tests/test_31b_prepare_real_uv.sh > "$L/31b" 2>&1 & p31b=$!
wait "$p31"; rc31=$?
wait "$p31b"; rc31b=$?

if grep -m1 '^SKIP' "$L/31"; then exit 0; fi  # no C compiler: there is nothing to run beside test_31b
passed() {  # <exit code> <log>: as run-all.sh judges a test: exit 0, no FAIL line, at least one ok line
  [ "$1" = 0 ] && ! grep -q '^FAIL' "$2" && grep -q '^ok ' "$2" && return 0
  { tail -n 60 "$2"; echo "exit $1; its FAIL lines:"; grep '^FAIL' "$2"; } | sed 's/^/  | /'; return 1  # FAIL lines last: run-all.sh shows only the end
}
passed "$rc31" "$L/31"; ok "test_31_prepare.sh passes while test_31b_prepare_real_uv.sh runs" $?
passed "$rc31b" "$L/31b"; ok "test_31b_prepare_real_uv.sh passes while test_31_prepare.sh runs" $?
[ "$(cat "$HELD/src/file" 2>/dev/null)" = held ]; ok "neither removed a staging clone that is not its own" $?
exit $fail
