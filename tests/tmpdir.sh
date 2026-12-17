# Sourced by the tests before their first mktemp. A test area must sit under a root the wall denies, outside the
# Bash tool's scratch folder /private/tmp/claude-<uid> (re-opened to every area, so site-new and site-run refuse an
# area there) and outside the per-user temp folder (getconf DARWIN_USER_TEMP_DIR: every area's sessions may read it,
# so site-new and site-run refuse an area there too). When TMPDIR is inside either, each test run gets its own
# mktemp folder under this worktree's gitignored .test-areas/ (removed when the test exits, whatever EXIT trap the test
# sets later), with git's search for a repo stopped at .test-areas (a plain-folder area must not find this worktree's
# repo). The run folder's `pid` file holds the test's own pid: only that process removes the folder (never a subshell
# of it), and verify.sh leaves the folder of a live test alone.
# TEST_SCRATCH_TMP keeps the old TMPDIR when it was the scratch folder (test_27a makes a refused area in it).
_tt="$(cd "${TMPDIR:-/tmp}" 2>/dev/null && pwd -P)"
_tu="$(cd "$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null)" 2>/dev/null && pwd -P)"
case "$_tt/" in
  /private/tmp/claude-*/*) TEST_SCRATCH_TMP="$_tt"; export TEST_SCRATCH_TMP; _tm=1 ;;
  "${_tu:-/nonexistent}"/*) _tm=1 ;;
  *) _tm= ;;
esac
if [ -n "$_tm" ]; then
  _tr="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
  # the owner pid: a child's parent is the shell that started it (no $(...): bash 3.2 forks a subshell for it, and
  # has no BASHPID)
  mkdir -p "$_tr/.test-areas" && _TEST_RUN_DIR="$(mktemp -d "$_tr/.test-areas/run.XXXXXX")" \
    && sh -c 'echo $PPID' > "$_TEST_RUN_DIR/pid" && read -r _TEST_RUN_OWNER < "$_TEST_RUN_DIR/pid" \
    && TMPDIR="$_TEST_RUN_DIR" && GIT_CEILING_DIRECTORIES="$_tr/.test-areas" \
    && export TMPDIR GIT_CEILING_DIRECTORIES
  # removes the run folder, only in the process that sourced this file (a subshell's EXIT trap runs it too)
  _test_run_clean() {
    [ -n "${_TEST_RUN_DIR:-}" ] && [ -n "${_TEST_RUN_OWNER:-}" ] || return 0
    sh -c "test \$PPID = $_TEST_RUN_OWNER" || return 0
    chmod -R u+w "$_TEST_RUN_DIR" 2>/dev/null; rm -rf "${_TEST_RUN_DIR:?}"
  }
  # a test's own `trap '<cmd>' EXIT` keeps the run folder's removal after its command
  trap() {
    if [ $# = 2 ] && [ "$2" = EXIT ]; then builtin trap "$1"'
_test_run_clean' EXIT; else builtin trap "$@"; fi
  }
  builtin trap _test_run_clean EXIT
fi
unset _tt _tr _tu _tm
