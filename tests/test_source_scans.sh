#!/usr/bin/env bash
# Scans of the whole source tree with plain grep, so CI also runs them on Linux for every PR (.github/workflows/tests.yml, job linux).
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
fail=0
SCAN="$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" || exit 1; trap 'rm -rf "${SCAN:?}"' EXIT
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# the factory's code, beside the helpers in lib/ (control.FOLDERS)
SIX="control delivery github ideas reports setup"

# ---- every python subprocess the factory starts uses -I
! grep -rn "sys.executable" bin lib $SIX | grep -v '"-I"'; ok "every sys.executable subprocess passes -I" $?
# any path to a factory script (BIN / "x", ROOT / "bin" / "x") in a command must follow "-I" (a shebang would start it without -I)
! grep -rnE '(BIN|"bin") / "' bin lib $SIX | grep -v SourceFileLoader | grep -v '"-I"'; ok "every subprocess of a factory python script passes -I" $?

# ---- names out (nor is GitHub's /users/{name} a home path)
named() { grep -rniE "eoin|/Users/" "$@" --exclude-dir=__pycache__ --exclude=test_source_scans.sh | sed -e 's|/users/{||g' | grep -iE "eoin|/Users/"; }
! named bin lib $SIX core agents skills templates bot docs README.md tests .claude-plugin; ok "no personal name or home path in plugin code or docs" $?
printf 'https://github.com/agent-factory-dev/x\n' > "$SCAN/org"; printf 'agent-factory-dev by Eoin\n' > "$SCAN/person"
! named "$SCAN/org" >/dev/null && named "$SCAN/person" >/dev/null; ok "...a link to the org passes, a person's name beside it does not" $?
printf 'rest("GET", f"/users/{slug}")\n' > "$SCAN/route"; printf '/%s/x/{y}\n' Users > "$SCAN/home"
! named "$SCAN/route" >/dev/null && named "$SCAN/home" >/dev/null; ok "...GitHub's route for a user passes, a home path does not" $?
exit $fail
