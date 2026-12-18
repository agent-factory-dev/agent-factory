# Test helpers for an area's site file (item 27b), sourced by tests: `. tests/site-file.sh` (needs ROOT or the repo as cwd).
# The site file is factory.md on the trusted main (<area>/.factory/repo), never the working tree. Commits go straight
# into the bare trusted repo with plumbing and the factory's own identity; nothing here touches a real repo or home.
#   site_sha <area>                 sha256 of main:factory.md in the trusted repo
#   approve_new <area>              the owner's first approval: site-new <area> --approve-site-file <that sha>
#   commit_site_file <area> <file>  commit <file> as factory.md on the trusted main (NOT approved: runs then hold)
#   put_site_file <area> <file>     commit it and approve it by its typed hash (first: site-new --approve-site-file,
#                                   later: site-approve <area> --site-file <sha256>)
#   sed_site_file <area> <sed-expr> edit the committed factory.md with sed, commit it and approve it
#   approved_before <area>          write an approval of main:factory.md by hand, as an older plugin may have made it
#                                   before a check it now fails (site-approve refuses such a file): runs must still refuse
_SF_ROOT="${ROOT:-$(pwd -P)}"
_sfgit() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@localhost \
  GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@localhost git -c core.hooksPath=/dev/null --git-dir="$1/.factory/repo" "${@:2}"; }
site_sha() { _sfgit "$1" cat-file blob main:factory.md | shasum -a 256 | cut -c1-64; }
approve_new() { "$_SF_ROOT/bin/site-new" "$1" --approve-site-file "$(site_sha "$1")" >/dev/null; }
commit_site_file() {
  local blob tree commit
  blob="$(_sfgit "$1" hash-object -w --no-filters -- "$2")" || return 1
  tree="$( { _sfgit "$1" ls-tree main | grep -v $'\tfactory.md$'; printf '100644 blob %s\tfactory.md\n' "$blob"; } | _sfgit "$1" mktree)" || return 1
  commit="$(_sfgit "$1" commit-tree "$tree" -p main -m "site file")" || return 1
  _sfgit "$1" update-ref refs/heads/main "$commit"
}
put_site_file() {
  commit_site_file "$1" "$2" || return 1
  if [ -e "$1/.factory/site-file.approved" ]; then "$_SF_ROOT/bin/site-approve" "$1" --site-file "$(site_sha "$1")" >/dev/null; else approve_new "$1"; fi
}
sed_site_file() {
  local f; f="$(mktemp "${TMPDIR:-/tmp}/sitefile.XXXXXX")" || return 1
  _sfgit "$1" cat-file blob main:factory.md | sed "$2" > "$f" && put_site_file "$1" "$f"; local rc=$?; rm -f "$f"; return $rc
}
approved_before() {
  printf 'sha256: %s\nblob: %s\napproved at: 2026-01-01T00:00:00Z\n' "$(site_sha "$1")" "$(_sfgit "$1" rev-parse main:factory.md)" > "$1/.factory/site-file.approved"
}
# The stub claude's checker answer (tests/stub_claude.py) for one command: with_checker pass|fail|fail-once <cmd...>
# (a mode file in $AGENT_FACTORY_HOME, removed after; installed code reads no test switch)
with_checker() {
  printf '%s\n' "$1" > "$AGENT_FACTORY_HOME/stub-checker" || return 1
  "${@:2}"; local rc=$?; rm -f "$AGENT_FACTORY_HOME/stub-checker"; return $rc
}
# The area's pinned plugin copy (27d), which every run loads (the home install first: bin/factory-install)
pin_area() { "$_SF_ROOT/bin/factory-install" --area "$1" >/dev/null; }
