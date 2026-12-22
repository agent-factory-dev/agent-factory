#!/usr/bin/env bash
# Scans of the whole source tree (moved here from tests 10, 18, 20 and 27a): plain grep and Python, so CI also runs them on
# Linux for every PR (.github/workflows/tests.yml, job linux).
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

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
! grep -rnE --exclude-dir=__pycache__ "(sent-back-limit|needs-approval|over-budget).*(sent-back-limit|needs-approval|over-budget)" bin/ lib/; ok "no held-reason list in bin/ or lib/" $?

# ---- every python subprocess the factory starts uses -I; no test bypass in bin/ or lib/
! grep -rn "FACTORY_TEST_FAKE_CLAUDE" bin lib; ok "no FACTORY_TEST_FAKE_CLAUDE in bin/ or lib/" $?
! grep -rn "sys.executable" bin lib | grep -v '"-I"'; ok "every sys.executable subprocess passes -I" $?
# any path to a factory script (BIN / "x", ROOT / "bin" / "x") in a command must follow "-I" (a shebang would start it without -I)
! grep -rnE '(BIN|"bin") / "' bin lib | grep -v SourceFileLoader | grep -v '"-I"'; ok "every subprocess of a factory python script passes -I" $?

# ---- names out
! grep -rniE "eoin|/Users/" bin lib core agents skills templates finish docs README.md tests .claude-plugin --exclude-dir=__pycache__ --exclude=test_source_scans.sh >/dev/null 2>&1; ok "no personal name or home path in plugin code or docs" $?

# ---- one parser for notify.json
grep -rIn "notify.json" bin lib | grep -v "^lib/notify.py\|^lib/area.py\|^bin/factory-notify\|^bin/site-check-wall\|^bin/site-migrate" | grep -v "#" | grep -q . && n=1 || n=0
[ $n = 0 ]; ok "notify.json is named only in lib/notify.py (one parser) and its tools" $?

# ---- no code reads sites/ under a factory home
! grep -rnIE '/ "sites"|"sites" /|sites_dir|/sites/' "$ROOT/bin" "$ROOT/lib" | grep -v __pycache__ | grep -v "/bin/site-migrate:"; ok "grep: no code reads sites/ under a factory home (bar the one-time site-migrate, which reads the old layout)" $?
exit $fail
