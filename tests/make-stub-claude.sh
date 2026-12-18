#!/usr/bin/env bash
# Build a tiny compiled stand-in for `claude` (a real executable, not a script, so the wall's
# "binary pinned" row passes honestly). usage: make-stub-claude.sh <out-file> [script-to-exec]
# It prints "2.1.341 (Claude Code)" for --version, else execs the script: the one given, else tests/stub_claude.py
# (the test builder, checker and item check: see its docstring; it answers in the real `claude -p --output-format json`
# shape, docs: usage-limit research, item 22). Prints nothing and exits 1 when there is no C compiler (callers then say SKIP).
set -u
out="$1"; target="${2:-$(cd "$(dirname "$0")" && pwd -P)/stub_claude.py}"
command -v cc >/dev/null 2>&1 || exit 1
src="$(mktemp "${TMPDIR:-/tmp}/stubclaude.XXXXXX")" || exit 1
mv "$src" "$src.c"; src="$src.c"
cat > "$src" <<'C'
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#ifndef TARGET
#define TARGET ""
#endif
int main(int argc, char **argv) {
  if (argc > 1 && strcmp(argv[1], "--version") == 0) { puts("2.1.341 (Claude Code)"); return 0; }
  if (TARGET[0]) { argv[0] = TARGET; execv(TARGET, argv); return 127; }
  puts("{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"result\":\"(stub claude) ok\",\"usage\":{\"input_tokens\":1,\"output_tokens\":1}}");
  return 0;
}
C
cc -O0 -o "$out" -DTARGET="\"$target\"" "$src" 2>/dev/null; rc=$?
rm -f "$src"
exit $rc
