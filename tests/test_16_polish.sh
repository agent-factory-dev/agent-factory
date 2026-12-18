#!/usr/bin/env bash
# Item 16: real-run polish. Skill tool for builder/checker (static), item-check fixtures and token record,
# full builder reply in the record, no record without state, recipe words, this area's own source in denyRead (no other area's),
# a source inside the factory home refused. Stub only; temp AGENT_FACTORY_HOME. The live parts (skill marker,
# calibration, source probe from test-b) are real runs, recorded in docs/proof-milestone-1.md.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c user.name=T -c user.email=t@t -c commit.gpgsign=false "$@"; }
H="$AGENT_FACTORY_HOME"
mkarea() { mkdir -p "$1"; printf '# %s\n' "$(basename "$1")" > "$1/README.md"; }
A="$H/areas/test"; B="$H/areas/test-b"; C="$H/areas/test-c"; D="$H/areas/test-d"; mkarea "$A"; mkarea "$B"; mkarea "$C"; mkarea "$D"

# ---- skill: tools lists, allow rules, marker
grep -q '^tools:.*Skill' agents/builder.md && grep -q '^tools:.*Skill' agents/checker.md; ok "builder and checker agents list the Skill tool" $?
grep -q 'WORK-ITEM-SKILL-LOADED' skills/work-item/SKILL.md; ok "work-item skill asks for its marker line" $?
python3 -I - "$ROOT" <<'PY'; ok "Skill allowed only as Skill(agent-factory:work-item) for builder and checker; no bare Skill" $?
import importlib.util, sys
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
for allowed in (w.builder_allowed("/x/work"), w.checker_allowed("/x/work")):
    parts = allowed.split(",")
    assert "Skill(agent-factory:work-item)" in parts and "Skill" not in parts, allowed
    assert not w.bare_tools_in(allowed), allowed
PY

# ---- item-check fixtures
[ $(ls tests/fixtures/item-check/clear-*.md | wc -l) -ge 9 ] && [ $(ls tests/fixtures/item-check/vague-*.md | wc -l) -ge 7 ]; ok "9 clear and 7 vague item-check fixtures" $?

# ---- item-check records real usage (fake claude that returns usage)
mkdir -p "$H/fakebin"
cat > "$H/fakebin/claude" <<'FAKE'
#!/usr/bin/env bash
[ "${1:-}" = "--version" ] && { echo "2.1.341 (Claude Code)"; exit 0; }
echo '{"type":"result","subtype":"success","is_error":false,"result":"ok\n{\"questions\": [], \"kind\": \"Task\"}","usage":{"input_tokens":10,"output_tokens":20,"cache_creation_input_tokens":300,"cache_read_input_tokens":4000}}'
FAKE
chmod +x "$H/fakebin/claude"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; bin/factory-install >/dev/null; bin/factory-install --area "$A" >/dev/null
FACTORY_CLAUDE="$H/fakebin/claude" bin/item-check "$A" tests/fixtures/item-check/clear-1.md >"$H/o1" 2>&1; ok "item-check with usage passes" $?
grep -q "Tokens: 4330" "$H/o1" && grep -q '^- tokens: 4330$' "$A"/.factory/checks/clear-1-check-*.md; ok "item-check prints and records its tokens (4330)" $?

# ---- recipe words
bin/site-new "$B" >/dev/null; approve_new "$B"
rc() { printf -- '---\nsite: test-b\nversion: 1\nwords:\n  item: %s\n---\n\n## Kinds of work\n### K\n- Checks: x\n' "$1" | bin/recipe-check --stdin "$B"; }
for w in held record building green merge; do rc "$w" >"$H/o" 2>&1; [ $? = 1 ] && grep -q "is a core" "$H/o"; ok "recipe-check rejects site word '$w'" $?; done
rc story >/dev/null 2>&1; ok "recipe-check accepts site word 'story'" $?

# ---- full reply in the record; no record without state; random temp names
python3 -I - "$ROOT" "$A/.factory" <<'PY'; ok "fenced keeps a long multi-line reply (cap 20000), fences neutralised; failed sidecar removes the markdown" $?
import importlib.machinery, importlib.util, sys, os
from pathlib import Path
root, site = sys.argv[1:]
loader = importlib.machinery.SourceFileLoader("site_run", root + "/bin/site-run")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("site_run", loader)); loader.exec_module(m)
long = "line\n" * 3000 + "```\nforged\n```"
f = m.records.fenced([long], "none")
assert f.count("```") == 2 and f.count("line") == 3000 and "\n" in f, "not whole"
assert len(m.records.fenced(["x" * 50000], "n")) < 20100
site = Path(site); run = m.Run("test", site, "z-item", None); runs = site / "items" / "z-item" / "runs"
orig = m.records.write_sidecar
def boom(side, state): raise OSError("disk full")
m.records.write_sidecar = boom
try: run.write(); raise SystemExit("no error")
except OSError: pass
assert not list(runs.glob("z-item-*")), list(runs.iterdir())
m.records.write_sidecar = orig
p = run.write(); assert p.with_suffix(".json").is_file()
names = set()
real_link = os.link
def spy(a, b): names.add(Path(a).name); real_link(a, b)
m.records.os.link = spy
for i in range(3):
    m.records.write_sidecar(runs / f"r{i}.json", {})
assert len(names) == 3 and all(str(os.getpid()) not in n for n in names), names
PY

# ---- an area's own source in its denyRead (never another area's); a source in the factory home refused
OUT="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-src.XXXXXX")" && pwd -P)"; trap 'rm -rf "${AGENT_FACTORY_HOME:?}" "${OUT:?}"' EXIT
S="$OUT/src"; mkdir -p "$S"; G -C "$S" init -q -b main; echo a > "$S/a"; printf -- '---\nsite: test-c\nversion: 1\nsettings:\n  finish: export\n---\n\n## Kinds of work\n### K\n- Checks: x\n' > "$S/factory.md"; G -C "$S" add a factory.md; G -C "$S" commit -q -m one
bin/site-new "$C" --source "$S" >/dev/null 2>"$H/e"; approve_new "$C"; ok "site-new <area> --source" $?
python3 -I - "$A" "$B" "$C" "$S" <<'PY'; ok "denyRead holds the area's own source (test-c) and no other area's: test and test-b do not list test-c's source" $?
import json, sys, os
a, b, c, s = sys.argv[1:]
dn = lambda area: json.load(open(f"{area}/.factory/config/settings.json"))["sandbox"]["filesystem"]["denyRead"]
assert s in dn(c) and os.path.realpath(s) in dn(c), dn(c)
for area in (a, b):
    assert s not in dn(area) and os.path.realpath(s) not in dn(area), (area, dn(area))
PY
bin/site-check-wall --static "$C" >"$H/w" 2>&1; ! grep "OPEN" "$H/w" | grep -q "denyRead"; ok "static wall check of test-c has no OPEN denyRead row with the source listed" $?
# .factory/source is one plain line (lib/source.py): the plain path -> denyRead holds exactly it; a comment, quotes, a trailing space,
# a tab or a second line are refused and the wall check fails closed (OPEN), never a half-parsed path
SV="$OUT/sv"; mkdir -p "$SV"; G -C "$SV" init -q -b main; echo a > "$SV/a"; G -C "$SV" add a; G -C "$SV" commit -q -m one
bin/site-new "$D" >/dev/null; approve_new "$D"
DENY() { python3 -I - "$ROOT" "$H" "$SV" "$1" <<'PY'
import importlib.util, sys, os
root, h, sv, want = sys.argv[1:]
s = importlib.util.spec_from_file_location("wall", root + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
try:
    d = w.deny_read(h + "/areas/test-d/.factory", os.path.expanduser("~/.claude"))
except w.SourceError:
    sys.exit(0 if want == "refuse" else 1)
assert want == "ok", "accepted a source line that should be refused"
assert sv in d and os.path.realpath(sv) in d, d
assert not [x for x in d if "#" in x or '"' in x or "'" in x or "\t" in x or x != x.strip()], d
PY
}
printf '%s\n' "$SV" > "$D/.factory/source"; DENY ok; ok "source form plain: denyRead holds exactly the path" $?
n=1
for form in "$SV  # mine" "\"$SV\"" "'$SV'  # x" "$SV   " "$SV	# tab"; do
  n=$((n+1)); printf '%s\n' "$form" > "$D/.factory/source"; DENY refuse; ok "source form $n: refused, the wall fails closed" $?
done
printf '%s\nbogus second line\n' "$SV" > "$D/.factory/source"
bin/site-check-wall --static "$D" >"$H/w2" 2>&1; [ $? = 1 ] && grep -q "OPEN" "$H/w2" && grep -q "test-d/.factory/source" "$H/w2"; ok "an unparsable .factory/source makes the wall check OPEN" $?
printf 'https://x.example/r.git\n' > "$D/.factory/source"
bin/site-check-wall --static "$D" >"$H/w3" 2>&1; [ $? = 1 ] && grep -q "OPEN" "$H/w3"; ok "a source check_source refuses makes the wall check OPEN" $?
bin/site-run "$D" >"$H/w4" 2>&1; [ $? != 0 ]; ok "site-run refuses with that .factory/source" $?
python3 -I - "$ROOT" "$H" <<'PY'; ok "a source inside the factory home or the area's state folder (or containing it) is refused" $?
import importlib.util, sys, os
root, h = sys.argv[1:]
def load(n, p):
    s = importlib.util.spec_from_file_location(n, root + p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
wall, source = load("wall", "/lib/wall.py"), load("source", "/lib/source.py")
for d in (h + "/plugin", h, os.path.dirname(h), h + "/areas/test/.factory/work"):
    os.makedirs(h + "/plugin", exist_ok=True)
    bad = source.problems(wall, h + "/areas/test/.factory", d, h)
    assert bad and ("factory" in bad[0] or "state folder" in bad[0]), (d, bad)
PY
exit $fail
