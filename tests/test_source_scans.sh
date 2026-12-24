#!/usr/bin/env bash
# Scans of the whole source tree (moved here from tests 10, 18, 20 and 27a): plain grep and Python, so CI also runs them on
# Linux for every PR (.github/workflows/tests.yml, job linux).
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
fail=0
SCAN="$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" || exit 1; trap 'rm -rf "${SCAN:?}"' EXIT
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# the factory's code, beside the helpers in lib/ (control.FOLDERS)
SIX="control delivery github ideas reports setup"

# ---- lists that belong to core/ontology.yaml
python3 -I - "$ROOT" <<'PY'
import re, sys, pathlib, importlib.util
root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("o", root / "core" / "ontology.py")
o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
bad = []
for f in sorted((root / "bin").iterdir()) + [root / "lib" / "wall.py"]:
    if not f.is_file() or f.suffix == ".pyc":
        continue
    # a stage list = three or more stage names inside quotes within one bracket/brace pair or line
    for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
        if len({s for s in o.load()["stages"] if re.search(r"""["']%s["']""" % s, line)}) >= 3:
            bad.append(f"{f.name}:{n}: {line.strip()}")
for b in bad: print(b)
sys.exit(1 if bad else 0)
PY
ok "no hard-coded stage list in bin/ or lib/" $?
! grep -rnE --exclude-dir=__pycache__ "(sent-back-limit|needs-approval|over-budget).*(sent-back-limit|needs-approval|over-budget)" bin/ lib/ $SIX; ok "no held-reason list in bin/ or the code" $?

# ---- every python subprocess the factory starts uses -I; no test bypass in bin/ or the code
! grep -rn "FACTORY_TEST_FAKE_CLAUDE" bin lib $SIX; ok "no FACTORY_TEST_FAKE_CLAUDE in bin/ or the code" $?
! grep -rn "sys.executable" bin lib $SIX | grep -v '"-I"'; ok "every sys.executable subprocess passes -I" $?
# any path to a factory script (BIN / "x", ROOT / "bin" / "x") in a command must follow "-I" (a shebang would start it without -I)
! grep -rnE '(BIN|"bin") / "' bin lib $SIX | grep -v SourceFileLoader | grep -v '"-I"'; ok "every subprocess of a factory python script passes -I" $?

# ---- names out (the org's name is no personal name: links to its repos need it; nor is GitHub's /users/{name} a home path)
named() { grep -rniE "eoin|/Users/" "$@" --exclude-dir=__pycache__ --exclude=test_source_scans.sh | sed -e 's/eoin-james-factory-lab//g' -e 's|/users/{||g' | grep -iE "eoin|/Users/"; }
! named bin lib $SIX core agents skills templates bot docs archive README.md tests .claude-plugin; ok "no personal name or home path in plugin code or docs" $?
printf 'https://github.com/eoin-james-factory-lab/x\n' > "$SCAN/org"; printf 'eoin-james-factory-lab by Eoin\n' > "$SCAN/person"
! named "$SCAN/org" >/dev/null && named "$SCAN/person" >/dev/null; ok "...the org's name passes, a person's name beside it does not" $?
printf 'rest("GET", f"/users/{slug}")\n' > "$SCAN/route"; printf '/%s/x/{y}\n' Users > "$SCAN/home"
! named "$SCAN/route" >/dev/null && named "$SCAN/home" >/dev/null; ok "...GitHub's route for a user passes, a home path does not" $?

# ---- one parser for notify.json
grep -rIn "notify.json" bin lib $SIX | grep -v "^lib/notify.py\|^lib/area.py" | grep -v "#" | grep -q . && n=1 || n=0
[ $n = 0 ]; ok "notify.json is named only in lib/notify.py (one parser) and its tools" $?

# ---- no code reads sites/ under a factory home
! grep -rnIE '/ "sites"|"sites" /|sites_dir|/sites/' "$ROOT/bin" "$ROOT/lib" $(printf "$ROOT/%s " $SIX) | grep -v __pycache__; ok "grep: no code reads sites/ under a factory home" $?
# ---- nothing in use loads a file that is not there, or anything of the archive
python3 -I - "$ROOT" <<'PY'
import re, sys, pathlib
root = pathlib.Path(sys.argv[1])
gone = "|".join(re.escape(p.stem) for d in ("bin", "lib") for p in (root / "archive" / d).iterdir() if not (root / d / p.name).exists())
loads = re.compile(rf"""["'/](?:{gone})\.py["']|\b_?(?:lib|load)\(["'](?:{gone})["']|["']bin["'](?: /|,) ["'](?:{gone})["']|from lib import.*\b(?:{gone})\b|["']archive/(?:bin|lib)""")
files = [f for d in ("bin", "bot", "lib", "tools", "control", "delivery", "github", "ideas", "reports", "setup") for f in (root / d).rglob("*") if f.is_file() and f.suffix in ("", ".py")]
bad = [f"{f.relative_to(root)}:{n}: {x.strip()}" for f in files for n, x in enumerate(f.read_text(errors="replace").splitlines(), 1) if loads.search(x)]
bad = [b for b in bad if not b.startswith("tools/ci_scope.py")]  # it only names the folder
print("\n".join(bad)); sys.exit(1 if bad else 0)
PY
ok "nothing in bin/, bot/, tools/ or the code loads a file of archive/" $?
exit $fail
