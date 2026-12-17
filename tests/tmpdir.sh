# Sourced by the tests before their first mktemp. A test area must sit under a root the wall denies and outside the
# Bash tool's scratch folder /private/tmp/claude-<uid> (re-opened to every area, so site-new and site-run refuse an
# area there). A sandboxed run's TMPDIR is inside that folder: then temp folders go under this worktree's
# gitignored .test-areas/ instead, with git's search for a repo stopped there (a plain-folder area must not find
# this worktree's repo). TEST_SCRATCH_TMP keeps the old TMPDIR (test_27a makes a refused area in it).
_tt="$(cd "${TMPDIR:-/tmp}" 2>/dev/null && pwd -P)"
case "$_tt/" in
  /private/tmp/claude-*/*)
    TEST_SCRATCH_TMP="$_tt"
    _tr="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
    mkdir -p "$_tr/.test-areas" && TMPDIR="$_tr/.test-areas" && GIT_CEILING_DIRECTORIES="$_tr/.test-areas" \
      && export TMPDIR TEST_SCRATCH_TMP GIT_CEILING_DIRECTORIES
    ;;
esac
unset _tt _tr
