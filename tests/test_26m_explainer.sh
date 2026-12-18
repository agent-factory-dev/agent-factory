#!/usr/bin/env bash
# Item 26m: the explainer page is generated from core/ontology.yaml, so it cannot drift.
# build.py runs; flow.json equals a fresh build; every ontology name is in it; index.html is self-contained.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
T="$(mktemp -d "${TMPDIR:-/tmp}/t26m.XXXXXX")"; trap 'rm -rf "$T"' EXIT
E=docs/explainer
if python3 -I $E/build.py "$T/fresh.json" >"$T/out" 2>&1; then echo "ok   build.py runs clean"; else echo "FAIL build.py: $(cat "$T/out")"; fi
if cmp -s "$T/fresh.json" $E/flow.json; then echo "ok   flow.json is fresh"; else echo "FAIL flow.json is stale: run python3 -I docs/explainer/build.py and commit it"; fi
python3 -I - "$ROOT" <<'PY'
import importlib.util, json, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("o", root / "core" / "ontology.py")
o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
O = o.load(); F = json.loads((root / "docs/explainer/flow.json").read_text())
def ok(name, bad):
    print(("ok   " if not bad else "FAIL ") + name)
    for b in bad: print("     " + b)
have = {"stages": [s["name"] for s in F["stages"]], "held_reasons": [s["name"] for s in F["held_reasons"]],
        "levels": [s["name"] for s in F["levels"]], "actions": [s["name"] for s in F["actions"]]}
for k, v in have.items():
    ok(f"every ontology {k} is in flow.json, in order, and nothing else", [] if v == list(O[k]) else [f"{v} != {list(O[k])}"])
ok("action levels match", [a["name"] for a in F["actions"] if a["level"] != O["actions"][a["name"]]])
ok("floors match", [] if F["floors"] == O["floors"] else ["floors differ"])
ok("actors person, builder, checker present", [a for a in ("person", "builder", "checker") if a not in [x["name"] for x in F["actors"]]])
h = (root / "docs/explainer/index.html").read_text()
bad = []
if "<title>How the factory works</title>" not in h: bad.append("title")
if not re.search(r'<meta name="claude:search" content="[^"]+">', h): bad.append("claude:search meta")
if re.search(r"<script[^>]*\ssrc=", h, re.I): bad.append("external script tag")
if "innerHTML" in h: bad.append("innerHTML")
if not h.startswith("<!DOCTYPE html>"): bad.append("doctype")
ok("index.html: title, claude:search meta, no external script, no innerHTML", bad)
PY
