# Sourced by the tests before their first mktemp. A test area must sit under a root the wall denies and outside the
# Bash tool's scratch folder /private/tmp/claude-<uid> (re-opened to every area, so site-new and site-run refuse an
# area there). A sandboxed run's TMPDIR is inside that folder: then each test run gets its own mktemp folder under
# this worktree's gitignored .test-areas/ (removed when the test exits, whatever EXIT trap the test sets later), with
# git's search for a repo stopped at .test-areas (a plain-folder area must not find this worktree's repo).
# TEST_SCRATCH_TMP keeps the old TMPDIR (test_27a makes a refused area in it).
_tt="$(cd "${TMPDIR:-/tmp}" 2>/dev/null && pwd -P)"
case "$_tt/" in
  /private/tmp/claude-*/*)
    TEST_SCRATCH_TMP="$_tt"
    _tr="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
    mkdir -p "$_tr/.test-areas" && _TEST_RUN_DIR="$(mktemp -d "$_tr/.test-areas/run.XXXXXX")" \
      && TMPDIR="$_TEST_RUN_DIR" && GIT_CEILING_DIRECTORIES="$_tr/.test-areas" \
      && export TMPDIR TEST_SCRATCH_TMP GIT_CEILING_DIRECTORIES
    _test_run_clean() { [ -n "${_TEST_RUN_DIR:-}" ] && chmod -R u+w "$_TEST_RUN_DIR" 2>/dev/null; [ -n "${_TEST_RUN_DIR:-}" ] && rm -rf "${_TEST_RUN_DIR:?}"; }
    # a test's own `trap '<cmd>' EXIT` keeps the run folder's removal after its command
    trap() {
      if [ $# = 2 ] && [ "$2" = EXIT ]; then builtin trap "$1"'
_test_run_clean' EXIT; else builtin trap "$@"; fi
    }
    builtin trap _test_run_clean EXIT
    ;;
esac
unset _tt _tr
