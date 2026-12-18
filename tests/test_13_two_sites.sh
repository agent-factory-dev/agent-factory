#!/usr/bin/env bash
# Item 13: two sites with their own recipes: each builder prompt holds only its own site's words and paths;
# approvals differ per site; one stub item each (test done, test-b held needs-approval); sidecar written atomically.
# Stub claude only (tests/stub_claude.py); temp AGENT_FACTORY_HOME.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
if ! tests/make-stub-claude.sh "$AGENT_FACTORY_HOME/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$AGENT_FACTORY_HOME/claude-stub"
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
AA="$AGENT_FACTORY_HOME/areas/test"; AB="$AGENT_FACTORY_HOME/areas/test-b"
for d in "$AA" "$AB"; do mkdir -p "$d"; printf '# test\n' > "$d/README.md"; done
. tests/site-file.sh
bin/site-new "$AA" >/dev/null; ok "site-new <area> test" $?
bin/site-new "$AB" >/dev/null; ok "site-new <area> test-b" $?
bin/factory-install >/dev/null && pin_area "$AA" && pin_area "$AB"; ok "factory-install (and --area for both)" $?
A="$AA/.factory"; B="$AB/.factory"; EV="$AGENT_FACTORY_HOME"/events
mkdir -p "$EV"
cat > "$AGENT_FACTORY_HOME/sf-a.md" <<'R'
---
site: test
version: 1
keeps_working:
  - test -f README.md
---

## Kinds of work
### Small text change
- For: a small edit to a text file (TESTONLY-MARKER).
- Checks: every "Done when" line is met.
R
cat > "$AGENT_FACTORY_HOME/sf-b.md" <<'R'
---
site: test-b
version: 1
words:
  item: story
approvals:
  merge: red
---

## Kinds of work
### Copy tweak
- For: a one-line copy edit (BEE-MARKER).
- Checks: the story's "Done when" line is met.
R
put_site_file "$AA" "$AGENT_FACTORY_HOME/sf-a.md"; ok "site file committed and approved: test" $?
put_site_file "$AB" "$AGENT_FACTORY_HOME/sf-b.md"; ok "site file committed and approved: test-b" $?
bin/recipe-check "$AA" >/dev/null; ok "recipe-check test" $?
bin/recipe-check "$AB" >/dev/null; ok "recipe-check test-b" $?

# ---- prompts and approvals, from site-run's own functions
python3 -I - "$ROOT" "$A" "$B" "$AGENT_FACTORY_HOME" <<'PY'; ok "build_prompt: each site has only its own words, recipe and paths; approvals differ" $?
import importlib.machinery, importlib.util, sys
root, a, b, h = sys.argv[1:]
loader = importlib.machinery.SourceFileLoader("site_run", root + "/bin/site-run")
spec = importlib.util.spec_from_loader("site_run", loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)
ra, rb = (m.recipe_lib.load(open(h + f"/sf-{n}.md").read()) for n in "ab")
pa = m.kinds.build_prompt("one", "# Item one\nDone when: x", ra, a + "/work/one", "item-one", "")
pb = m.kinds.build_prompt("two", "# Item two\nDone when: y", rb, b + "/work/two", "item-two", "fix it")
assert "story = " not in pa and "item = story" not in pa, "test prompt has test-b's word"
assert "item = story" in pb and "story" in pb
assert "TESTONLY-MARKER" in pa and "BEE-MARKER" not in pa
assert "BEE-MARKER" in pb and "TESTONLY-MARKER" not in pb
assert "areas/test/" not in pb and "areas/test-b/" not in pa
assert a + "/" not in pb and b + "/" not in pa
assert "site: test\n" not in pb and "site: test-b" not in pa
assert "SENT BACK" in pb and "SENT BACK" not in pa
la, lb = m.policy(ra), m.policy(rb)
assert la != lb, (la, lb)
PY

# ---- one stub item each
sed 's/^# .*/# Item for test/' tests/fixtures/item-clear.md > "$A/inbox/one.md"
sed 's/^# .*/# Story for test-b/' tests/fixtures/item-clear.md > "$B/inbox/two.md"
bin/site-run "$AA" >"$AGENT_FACTORY_HOME/oa" 2>&1; [ $? = 0 ]; ok "test: item done (exit 0)" $?
bin/site-run "$AB" >"$AGENT_FACTORY_HOME/ob" 2>&1; [ $? = 1 ]; ok "test-b: item held (exit 1)" $?
python3 -I - "$EV" "$(cat "$A/id")" "$(cat "$B/id")" <<'PY'; ok "events: test done; test-b held needs-approval; separate files (keyed by area id)" $?
import json, sys
ids = {"test": sys.argv[2], "test-b": sys.argv[3]}
def last(site, item):
    return [json.loads(l) for l in open(f"{sys.argv[1]}/{ids[site]}.jsonl") if json.loads(l)["item"] == item][-1]
assert last("test", "one")["stage"] == "done"
e = last("test-b", "two")
assert e["stage"] == "held" and e["reason"] == "needs-approval", e
assert all(json.loads(l)["site"] == "test" and json.loads(l)["area"] == ids["test"] for l in open(f"{sys.argv[1]}/{ids['test']}.jsonl"))
PY
git -C "$A/repo" log --oneline main | grep -q "Merge item-one" && ! git -C "$B/repo" log --oneline main | grep -q "item-two"; ok "test merged; test-b not merged" $?
[ ! -e "$A/repo/stub-two.txt" ] && ! git -C "$A/repo" cat-file -e main:stub-two.txt 2>/dev/null && ! git -C "$B/repo" cat-file -e main:stub-one.txt 2>/dev/null; ok "neither repo has the other's file" $?
grep -q "needs-approval" "$B"/items/two/runs/two-2*.md && grep -qF "site-approve $AB two" "$B"/items/two/runs/two-2*.md; ok "test-b record names needs-approval and site-approve" $?
! grep -q "two" "$A"/items/*/runs/*.md 2>/dev/null || ! grep -l "test-b" "$A"/items/*/runs/*.md >/dev/null 2>&1; ok "test's records do not mention test-b" $?
# ---- sidecar: atomic (no temp left), whole JSON, one per record, never overwritten
python3 -I - "$A/items/one/runs" "$B/items/two/runs" <<'PY'; ok "sidecars: valid JSON, no temp files left" $?
import glob, json, os, sys
for d in sys.argv[1:]:
    assert not glob.glob(d + "/.*.tmp"), "temp left"
    md = [f for f in glob.glob(d + "/*.md") if "-check-" not in f]
    assert md
    for f in md:
        s = json.load(open(f[:-3] + ".json"))
        assert s["record"] == os.path.basename(f)
PY
python3 -I - "$ROOT" "$A/items/one/runs" <<'PY'; ok "write_sidecar: never overwrites, cleans its temp, no partial file on a failed write" $?
import importlib.machinery, importlib.util, os, sys, glob
root, runs = sys.argv[1:]
spec = importlib.util.spec_from_file_location("records", root + "/lib/records.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
from pathlib import Path
p = Path(runs) / "x-20260101T000000000000Z.json"
m.write_sidecar(p, {"a": 1})
try:
    m.write_sidecar(p, {"a": 2}); raise SystemExit("overwrote")
except FileExistsError:
    pass
assert p.read_text().count('"a": 1') == 1
q = Path(runs) / "y-20260101T000000000000Z.json"
try:
    m.write_sidecar(q, {"a": object()}); raise SystemExit("no error")
except TypeError:
    pass
assert not q.exists() and not glob.glob(runs + "/.*.tmp")
PY
exit $fail
