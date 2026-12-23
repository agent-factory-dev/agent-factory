#!/usr/bin/env bash
# Item 14: the docs match what is built. Commands, bin/ coverage, no GitHub-as-current, glossary and
# the core tables against core/ontology.yaml, and the cut config keys. No Claude, no network, no temp home.
set -u
cd "$(dirname "$0")/.."
python3 -I - "$(pwd -P)" <<'PY'
import importlib.util, pathlib, re, sys

root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("o", root / "core" / "ontology.py")
o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
onto = o.load()
history = {"proof-milestone-1.md", "wall-check-results.md"}  # dated records of past runs, not instructions
docs = [root / "README.md"] + sorted(p for p in (root / "docs").glob("*.md") if p.name not in history) + sorted((root / "docs" / "how-to").glob("*.md"))
text = {p: p.read_text() for p in docs}
fail = []
def ok(name, bad):
    print(("ok   " if not bad else "FAIL ") + name)
    for b in bad: print("     " + b)
    if bad: fail.append(name)

bins = sorted(p.name for p in (root / "bin").iterdir() if p.is_file())
# 1. every command named in the docs exists in bin/
cmd = re.compile(r"(?<![\w/-])((?:site|factory)-[a-z]+(?:-[a-z]+)*|recipe-check|item-check)(?![\w-]|\.md)")
sessions = {"factory-funnel", "factory-worker", "factory-ontology", "factory-refinement", "factory-watcher"}  # Claude session names, not commands
bad = [f"{p.name}: {m}" for p, t in text.items() for m in sorted(set(cmd.findall(t))) if m not in bins and m not in sessions and m not in onto["held_reasons"] and m not in onto["actions"]]
ok("every command in the docs exists in bin/", bad)
# 2. every bin/ script is in the README and in at least one other doc
bad = [b for b in bins if f"`{b}`" not in text[root / "README.md"]]
bad += [b for b in bins if not any(b in t for p, t in text.items() if p.name != "README.md")]
ok("every bin/ script appears in the docs", bad)
# 3. nothing describes GitHub issues, boards or pull requests as current
later = ("Later", "No GitHub", "no GitHub", "not built", "like merging any pull request", "push-pr")  # push-pr: the one current use
bad = [f"{p.name}:{n}: {l.strip()}" for p, t in text.items() if p.name != "ci.md" for n, l in enumerate(t.splitlines(), 1)  # ci.md: this repo's own CI
       if re.search(r"GitHub|pull request|\bissues?\b|site-merge", l) and not any(k in l for k in later)]
ok("no doc describes GitHub issues or pull requests as current", bad)
# 4. glossary has every ontology word, stage, held reason, level and action
g = text[root / "docs" / "glossary.md"]
bad = [f"word {w}" for w in onto["words"] if not re.search(rf"^\| {w} \|", g, re.M)]
bad += [f"{k} {v}" for k in ("stages", "held_reasons", "levels") for v in onto[k] if f"`{v}`" not in g]
bad += [f"action {a}" for a in onto["actions"] if f"`{a}`" not in g]
ok("glossary.md has every word, stage, held reason, level and action in core/ontology.yaml", bad)
# 5. site-recipe.md tables: words, levels, actions (with lowest level), floors
r = text[root / "docs" / "site-recipe.md"]
def rows(title):
    m = re.search(rf"^{re.escape(title)}.*?\n\n?(\|.*?)(?=\n\n|\Z)", r, re.M | re.S)
    return [[c.strip().strip("`") for c in l.strip("|").split("|")] for l in m.group(1).splitlines()[2:]]
bad = []
if [x[0] for x in rows("Core words")] != onto["words"]: bad.append("words differ")
if [x[0] for x in rows("Levels, lowest")] != onto["levels"]: bad.append("levels differ")
if {x[0]: x[1] for x in rows("Core actions")} != onto["actions"]: bad.append("actions differ")
f = onto["floors"]
if f"from {f['send_backs_min']} to {f['send_backs_max']}" not in r: bad.append("send_backs floor")
if f"not {f['checker_model_not']}" not in r: bad.append("checker model floor")
ok("site-recipe.md words, levels, actions and floors match core/ontology.yaml", bad)
# 6. send_backs range wherever the docs give it
bad = [p.name for p in (root / "docs" / "structure.md", root / "docs" / "how-it-works.md")
       if f"{f['send_backs_min']} to {f['send_backs_max']}" not in text[p]]
ok("structure.md and how-it-works.md give the send_backs range", bad)
# 7. the cut config keys and folders are described only in cuts.md
bad = [f"{p.name}: {k}" for p, t in text.items() if p.name != "cuts.md"
       for k in ("held_after_minutes", "item_source", "item-sources/", "item-checks/", "roles/") if k in t]
ok("the cut keys and folders appear only in cuts.md", bad)
bad = [d for d in ("item-sources", "item-checks", "roles") if (root / d).exists()]
ok("the cut folders are gone", bad)
sys.exit(1 if fail else 0)
PY
