#!/usr/bin/env bash
# What the pages of this repository name exists: links to files, commands of bin/, `factory` commands, test patterns. Not checked:
# links to other sites, and archive/ and CHANGELOG.md, which describe earlier versions. No Claude, no network.
set -u
cd "$(dirname "$0")/.."
python3 -I - <<'PY'
import pathlib, re, sys

root = pathlib.Path.cwd()
pages = [p for p in sorted(root.rglob("*.md")) if not {"archive", ".git", ".claude", ".test-areas", "fixtures", "agents"} & set(p.relative_to(root).parts[:-1])]
pages = [p for p in pages if p.name != "CHANGELOG.md" and p != root / "docs/cuts.md"]  # both name what is gone
pages += sorted((root / "agents").glob("*.md"))
text = {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in pages}
bins = {p.name for p in (root / "bin").iterdir()}
commands = {p.stem.replace("_", "-") for p in root.glob("*/cmd/*.py")}
tests = [p.name for p in (root / "tests").glob("test_*")]
fail = 0


def ok(name, bad):
    global fail
    print(("ok   " if not bad else "FAIL ") + name)
    for b in bad:
        print("     " + b)
    fail |= bool(bad)


def code(t):
    """What a page shows as code: fenced blocks and `spans`."""
    blocks = re.findall(r"^ *```[^\n]*\n(.*?)^ *```", t, re.M | re.S)
    return blocks + re.findall(r"`([^`\n]+)`", re.sub(r"^ *```.*?^ *```", "", t, flags=re.M | re.S))


def links(t):
    t = re.sub(r"^ *```.*?^ *```", "", t, flags=re.M | re.S)
    t = re.sub(r"`[^`\n]*`", "", t)
    return re.findall(r"\]\(([^)\s]+)\)", t) + re.findall(r"\b(?:src|srcset|href)=\"([^\"\s]+)\"", t)


bad, n = [], 0
for name, t in text.items():
    for to in links(t):
        if re.match(r"[a-z]+:|#", to):
            continue
        n += 1
        if not ((root / name).parent / to.split("#")[0]).exists():
            bad.append(f"{name}: {to}")
ok(f"every link to a file leads to one ({n} links)", bad)

bad, n = [], 0
for name, t in text.items():
    for c in code(t):
        found = re.findall(r"(?<![\w./-])(?:[\w.~$/-]*/)?bin/([a-z][\w-]*)", c) + re.findall(r"(?:^|[\s;&|(])((?!factory-site\b)(?:site|factory)-[a-z]+(?:-[a-z]+)*|recipe-check|item-check)(?=\s|$)", c, re.M)
        n += len(found)
        bad += [f"{name}: {x}" for x in found if x not in bins]
ok(f"every command of bin/ that a page shows is there ({n} times)", bad)

bad, n = [], 0
for name, t in text.items():
    for c in code(t):
        for x in re.findall(r"(?:^|[\s;&|(/])factory ([a-z][a-z-]*)", c, re.M):
            n += 1
            if x not in commands and x != "my-cmd":  # docs/README.md: the example of a name
                bad.append(f"{name}: factory {x}")
ok(f"every `factory` command that a page shows is there ({n} times)", bad)

bad, n = [], 0
for name, t in text.items():
    for c in code(t):
        for x in re.findall(r"tests/run-all\.sh (?:--noclaude |-j \d+ )+([a-z]\w*)", c):
            n += 1
            if not any(x in f for f in tests):
                bad.append(f"{name}: {x}")
ok(f"every test pattern that a page shows matches a test ({n} times)", bad)

# GitHub takes a <name> outside code marks for an HTML tag and drops it, so the address leads somewhere else. An address here is
# anything with a slash: a full one, one without http, a relative link, one that starts with the placeholder.
bad, n = [], 0
for p in sorted((root / "docs").rglob("*.md")):
    t = p.read_text(encoding="utf-8")
    n += len(re.findall(r"https?://|\bwww\.", t))
    t = re.sub(r"^ *```[^`\n]*\n.*?^ *```", "", t, flags=re.M | re.S)  # a fence's first line holds no other backtick
    t = re.sub(r"(?<!`)(`+)(?!`)(?:(?!\n *\n).)+?(?<!`)\1(?!`)", "", t, flags=re.S)  # a span may run over lines of a paragraph
    found = re.findall(r"[^\s<>\"]*<(?!(?:a|br|img|p|source|sub|sup)\b|[a-z]+:)[A-Za-z][^<>\n]*>[^\s<>\"]*", t)
    bad += [f"{p.relative_to(root)}: {x}" for x in found if "/" in x]
ok(f"every <name> in an address of docs/ is in code marks ({n} addresses)", bad)

ok("every command in bin/ is named on a page", [b for b in sorted(bins) if not any(re.search(rf"(?<![\w-]){b}(?![\w-])", t) for t in text.values())])
ok("agents/, archive/, core/ and skills/ say what they are", [d for d in ("agents", "archive", "core", "skills") if not (root / d / "README.md").is_file()])
sys.exit(fail)
PY
