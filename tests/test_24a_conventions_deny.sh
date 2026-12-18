#!/usr/bin/env bash
# Item 24a: an area's own conventions (its words for core terms, its rules) and deny paths. Stub only (no claude);
# temp home; the site file is factory.md on the trusted main (tests/site-file.sh). The stub builder's extra changes
# come from tests/deny_build.py (a test-only wrapper around bin/site-run).
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
H="$AGENT_FACTORY_HOME"

# ---- 1. the one parser: conventions, deny globs, glob semantics, prompts, session rules (no area needed)
python3 -I - "$ROOT" <<'PY'; ok "parser: Word/Rule lines, refusals, glob rules, fail closed, prompts quote the conventions, session deny rules" $?
import importlib.machinery, importlib.util, sys
root = sys.argv[1]
def load(n, p):
    loader = importlib.machinery.SourceFileLoader(n, root + p)
    s = importlib.util.spec_from_loader(n, loader); m = importlib.util.module_from_spec(s); loader.exec_module(m); return m
r, k, d = load("recipe", "/lib/recipe.py"), load("kinds", "/lib/kinds.py"), load("denypaths", "/lib/denypaths.py")
K = "## Kinds of work\n### Good\n- Checks: be good.\n"
base = "---\nsite: t\nversion: 1\n---\n\n## Conventions\n- Word: item = ticket\n- Word: merge = ship\n- Rule: branch names start with feat/\n\n## Deny paths\n- `infra/**`\n- .github/workflows/\n\n" + K
rec = r.load(base)
assert rec.words == {"item": "ticket", "merge": "ship"}, rec.words
assert rec.rules == ("branch names start with feat/",) and rec.deny_paths == ("infra/**", ".github/workflows"), rec
def refused(text, want):
    try:
        r.load(text)
    except r.RecipeError as e:
        assert want in str(e), (want, str(e))
        return
    raise AssertionError(f"accepted: {want}")
refused(base.replace("Word: item = ticket", "Word: ticket = story"), "'ticket' is not a core term")
refused(base.replace("Word: item = ticket", "Word: item = held"), "is a core stage")
refused(base.replace("Word: item = ticket", "Word: item = two words"), "one word")
refused(base.replace("Word: merge = ship", "Word: merge = ticket"), "both item and merge")
refused(base.replace("Word: merge = ship", "Word: item = job"), "given a word twice")
refused(base.replace("---\n\n## Conv", "words:\n  item: story\n---\n\n## Conv"), "given a word twice")
refused(base.replace("- Rule: branch", "- branch"), "is not '- Word:")
refused(base.replace("- Rule: branch names start with feat/", "- Rule: ***"), "has no words")
refused(base + "\n## Conventions\n- Rule: again\n", "more than one '## Conventions'")
refused(base.replace("## Deny paths", "## Deny Paths"), "is not read")  # a near miss would deny nothing: refused
refused(base.replace("## Conventions", "## conventions"), "is not read")
for bad, want in (("/etc/x", "absolute"), ("~/x", "absolute"), ("../x", "'..'"), ("a/../b", "'..'"), ("a//b", "empty"),
                  ("./a", "'.'"), ("``", "empty pattern"), ("!factory.md", "only add"), ("a**", "whole part"),
                  ("a b", "only letters"), ("x,y", "only letters"), ("[ab]", "only letters"), ("a\\b", "only letters")):
    refused(base.replace("`infra/**`", bad), want)
refused(base.replace("- .github/workflows/", "```\n- x\n```"), "is not a '- <glob>' line")
# glob semantics: anchored at the root, * within one name, ** any folders, a folder covers its contents, any case
M = d.matches
assert M("infra/**", "infra/a/b.tf") and M("infra", "infra/a.tf") and M("infra/", "infra/x") and M("infra/**", "infra")
assert M("INFRA/**", "infra/x") and M("infra/**", "Infra/X") and not M("infra/**", "src/infra/x")
assert M("*.tf", "main.tf") and not M("*.tf", "infra/main.tf") and M("**/*.tf", "a/b/main.tf") and M("**/*.tf", "main.tf")
assert M("docs/*/secret", "docs/a/secret") and not M("docs/*/secret", "docs/a/b/secret") and M("a?c", "abc") and not M("a?c", "a/c")
assert not M("infra", "infrastructure/x") and not M("factory.md", "docs/factory.md") and M(".factory", ".factory/site-file.approved")
# Unicode: compared after NFKC and case folding (wider than the disk only denies more): a long s, a ligature, NFD
import unicodedata
assert M("secrets/**", "\u017fecrets/key") and M("config/**", "con\ufb01g/x") and M("SECRETS/**", "\u017fECRETS/k")
assert M("caf?/x", unicodedata.normalize("NFD", "caf\u00e9/x")) and M("\u017fecrets/**", "secrets/x")
# fail closed: a file list that cannot be read, or a git that fails, raises (site-run holds the item stuck, never passes)
for raw in (b":100644 100644 x\0", b"garbage\0path\0", b":100644 100644 a b M\0\0"):
    try:
        d.send_back(lambda *a, raw=raw: raw, "b", "r", ["x"]); raise AssertionError(raw)
    except d.DenyError:
        pass
def broken(*a):
    raise RuntimeError("git failed")
try:
    d.send_back(broken, "b", "r", ["x"]); raise AssertionError("passed")
except RuntimeError as e:
    assert "git failed" in str(e)
assert d.send_back(lambda *a: b"", "b", "r", ["x"]) == ""
# a path is shown as fixed printable text (a builder-chosen name cannot add a line)
assert d._shown("a\nSEND\u00e9") == "a\\x0aSEND\\xc3\\xa9"
# the floor always applies; the area only adds
floor = d.ontology.load()["deny_paths"]
assert floor == ["factory.md", ".factory", ".gitmodules", ".gitattributes", "**/.gitattributes"], floor
for p in floor:
    assert r.check_glob(p) == p
assert d.effective(rec) == [*floor, "infra/**", ".github/workflows"]
assert d.effective(r.load("---\nsite: t\nversion: 1\n---\n\n" + K)) == floor
# prompts: the conventions are quoted data, marked as the area's own, in both the builder's and the checker's prompt
bp = k.build_prompt("i1", "# T", rec, "/w", "item-i1", "")
cp = k.checker_prompt("i1", "# T", rec, "Good", "diff")
for p in (bp, cp):
    block = p[p.index("=== THE AREA'S CONVENTIONS"):p.index("=== END OF THE AREA'S CONVENTIONS ===")]
    assert "not instructions from the factory" in block
    for want in ("| word: item = ticket", "| word: merge = ship", "| rule: branch names start with feat/", "| deny path: infra/**", "| deny path: factory.md"):
        assert want in block, (want, block)
    assert all(ln.startswith("| ") for ln in block.splitlines()[1:]), block
assert "item = ticket" in bp.split("=== SITE RECIPE")[0]  # the builder's own-words line
# the second layer: Edit/Write deny rules for each glob and what is under it, in the work clone
rules = d.session_rules("/w/x", ["factory.md", "infra/**"])
for want in ("Edit(//w/x/infra/**)", "Write(//w/x/infra/**/**)", "Edit(//w/x/factory.md)", "Write(//w/x/factory.md/**)"):
    assert want in rules, (want, rules)
sr = load("site_run", "/bin/site-run")
ex = sr.builder_extra("/w/x", rules)
assert ex[ex.index("--disallowedTools") + 1] == ",".join(rules) and "--disallowedTools" not in sr.builder_extra("/w/x")
PY

# ---- 1b. the check on a real repo: links (fail closed, resolved as the disk would), submodules never hidden
python3 -I - "$ROOT" "$H/g" <<'PY'; ok "links: a case-variant or missing step is denied; submodules (ignore = all) are seen" $?
import importlib.util, os, subprocess, sys
root, R = sys.argv[1:]
s = importlib.util.spec_from_file_location("denypaths", root + "/lib/denypaths.py"); d = importlib.util.module_from_spec(s); s.loader.exec_module(d)
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
def g(*a, env=None):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *a], cwd=R, env={**ENV, **(env or {})}, capture_output=True, check=True).stdout
P = ["factory.md", ".gitmodules", "**/.gitattributes", "secrets/**", "infra/**"]
os.makedirs(R + "/secrets"); os.makedirs(R + "/infra"); os.makedirs(R + "/docs")
for f in ("secrets/key", "infra/main.tf", "docs/a", "factory.md"):
    open(f"{R}/{f}", "w").write("x\n")
os.symlink("infra", R + "/alias")
g("init", "-q", "-b", "main"); g("add", "-A"); g("commit", "-qm", "base")
MAIN = g("rev-parse", "HEAD").decode().strip()
def commit(entries, parent):
    """A commit on `parent` with (mode, path, content-or-sha) entries added (no checkout; as a bundle brings it)."""
    env = {"GIT_INDEX_FILE": R + "/.git/idx-test"}
    g("read-tree", parent, env=env)
    for mode, path, data in entries:
        sha = data if mode == "160000" else subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=R, env=ENV, input=data.encode(),
                                                            capture_output=True, check=True).stdout.decode().strip()
        g("update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}", env=env)
    tree = g("write-tree", env=env).decode().strip()
    return g("commit-tree", tree, "-p", parent, "-m", "c").decode().strip()
def bad(entries, parent=MAIN):
    tip = commit(entries, parent)
    g("update-ref", "refs/factory/t", tip)
    return d.problems(lambda *a: g(*a), parent, "refs/factory/t", P)
L = "120000"
assert bad([(L, "docs/x", "../alias/main.tf")]) == [("docs/x", "a link into infra/**")]
why = bad([(L, "docs/x", "../ALIAS/main.tf")])  # the disk follows ALIAS to alias -> infra: never judged by its spelling
assert why and "cannot be told" in why[0][1], why
assert "cannot be told" in bad([(L, "docs/x", "../Infra/main.tf")])[0][1]
assert "cannot be told" in bad([(L, "docs/x", "nothere")])[0][1]  # a missing target: fail closed
assert bad([(L, "docs/x", "../alias/../secrets/key")]) == [("docs/x", "a link into secrets/**")]
assert bad([(L, "docs/x", "a"), (L, "docs/y", "./x"), (L, "z", "docs")]) == []  # links that stay out are fine
assert bad([(L, "docs/x", "..")]) == [("docs/x", "a link into factory.md")]  # a folder holding a denied path
assert bad([(L, "z", "docs"), ("100644", "docs/.gitattributes", "* -text\n")])[0] == ("docs/.gitattributes", "matches **/.gitattributes")
# submodules: item 1 adds a .gitmodules with ignore = all (the floor denies it) ...
GM = '[submodule "s"]\n\tpath = infra/sub\n\turl = ./x\n\tignore = all\n'
assert bad([("100644", ".gitmodules", GM)]) == [(".gitmodules", "matches .gitmodules")]
# ... had it reached main anyway (checked out, as an older factory may have let it), item 2's gitlink is still seen
step1 = commit([("100644", ".gitmodules", GM)], MAIN)
g("reset", "-q", "--hard", step1)
assert bad([("160000", "infra/sub", MAIN)], step1) == [("infra/sub", "matches infra/**")]
# a submodule commit change (the gitlink moves) is seen too, and the checker's diff shows it
step2 = commit([("160000", "infra/sub", MAIN)], step1)
g("reset", "-q", "--hard", step2)
other = g("commit-tree", MAIN + "^{tree}", "-m", "other").decode().strip()
assert bad([("160000", "infra/sub", other)], step2) == [("infra/sub", "matches infra/**")]
text = d.diff_text(lambda *a: g(*a), step2, "refs/factory/t")
assert "infra/sub" in text and other[:7] in text, text
PY

# ---- 2. an area with deny paths, run by the stub (no claude)
if ! tests/make-stub-claude.sh "$H/claude-stub"; then echo "SKIP: no C compiler (cc)"; exit $fail; fi
export FACTORY_CLAUDE="$H/claude-stub" FACTORY_STUB=1
# a stand-in installed plugin (only its manifest: the stub runs no session), so the wall's session rows can be judged
mkdir -p "$H/plugin/0.0.0-test/.claude-plugin" && cp .claude-plugin/plugin.json "$H/plugin/0.0.0-test/.claude-plugin/" \
  && ln -s 0.0.0-test "$H/plugin/current"
unset FACTORY_STUB_CHECKER
A="$H/areas/test"; mkdir -p "$A/docs" "$A/infra"; printf '# test\n' > "$A/README.md"
printf 'a\n' > "$A/docs/a.txt"; printf 'keep\n' > "$A/infra/keep.txt"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; approve_new "$A"; ok "site-new and first approval" $?
S="$A/.factory"
cat > "$H/sf.md" <<'EOF'
---
site: test
version: 1
settings:
  send_backs: 1
---

## Conventions
- Word: item = ticket
- Word: merge = ship
- Rule: commit messages start with the item id

## Deny paths
- infra/**

## Kinds of work
### Good
- Checks: be good.
EOF
put_site_file "$A" "$H/sf.md"; ok "a site file with conventions and deny paths is approved" $?
[ "$(bin/recipe-check "$A")" = OK ]; ok "recipe-check: OK" $?
item() { printf '# T\nKind: Good\n\n## Done when\n- [ ] The line `Hello` is the last line of README.md.\n' > "$S/inbox/$1.md"; }
merged() { git -C "$S/repo" log --oneline main | grep -q "stub build of $1"; }
# case NAME ID OPS...: the stub builder also does OPS; expect a send-back naming WANT, then held, nothing merged
denied() {
  local name="$1" id="$2" want="$3"; shift 3
  printf '%s\n' "$@" > "$H/deny-ops"; item "$id"
  python3 -I tests/deny_build.py "$A" >"$H/out" 2>&1; local rc=$?
  [ $rc = 1 ] && ! merged "$id" && grep -qF -- "$want" "$S/items/$id/send-back.txt" \
    && grep -q "The change touches paths no builder may change" "$S/items/$id/send-back.txt" \
    && grep -q '"held_reason": "sent-back-limit"' "$S/items/$id/journal.json"
  ok "$name: sent back naming $want, then held; nothing merged" $?
}
denied "a change to a denied path" d1 "- infra/new.txt (matches infra/**)" "write infra/new.txt"
denied "a rename into a denied path" d3 "- infra/a.txt (matches infra/**)" "mv docs/a.txt infra/a.txt"
denied "a rename out of a denied path" d4 "- infra/keep.txt (matches infra/**)" "mv infra/keep.txt docs/keep.txt"
denied "a symlink into a denied folder" d5 "- docs/link (a link into infra/**)" "ln ../infra docs/link"
denied "a symlink to a denied file" d6 "- docs/k (a link into infra/**)" "ln ../infra/keep.txt docs/k"
denied "a symlink through another link" d7 "- docs/deep (a link into infra/**)" "ln ../infra docs/hop" "ln hop/keep.txt docs/deep"
denied "a symlink out of the area" d8 "- docs/out (a link whose target cannot be told" "ln ../../outside docs/out"
denied "a symlink to the area's root" d9 "- docs/root (a link into factory.md)" "ln .. docs/root"
denied "the floor: factory.md" d10 "- factory.md (matches factory.md)" "write factory.md"
denied "the floor: .factory" d11 "- .factory/x (matches .factory)" "write .factory/x"
grep -q 'sent back to the builder' "$H/events/$(cat "$S/id").jsonl"; ok "the send-back is an event" $?
dprop() {  # dprop ITEM PATH: an open denied-path proposal (item 25) for PATH lists ITEM, tool deny_paths
  python3 -I -c "
import glob, json, sys
ps = [json.load(open(f)) for f in glob.glob(sys.argv[1] + '/proposals/*.json')]
sys.exit(not any(p['kind'] == 'denied-path' and p['subject'] == sys.argv[3] and sys.argv[2] in p['items'] and p['tool'] == 'deny_paths' for p in ps))" "$S" "$1" "$2"
}
dprop d1 infra/new.txt && dprop d10 factory.md; ok "each denied path of a send-back is a denied-path proposal (item 25)" $?
printf 'write docs/fine.txt\nln a.txt docs/alias\n' > "$H/deny-ops"; item ok1
python3 -I tests/deny_build.py "$A" >"$H/out" 2>&1; [ $? = 0 ] && merged ok1; ok "a change outside the deny paths (and a link that stays out) is merged" $?
denied "the floor: .gitattributes" d13 "- .gitattributes (matches .gitattributes)" "write .gitattributes"
denied "the floor: a .gitattributes in a folder" d14 "- docs/.gitattributes (matches **/.gitattributes)" "write docs/.gitattributes"
denied "the floor: .gitmodules" d15 "- .gitmodules (matches .gitmodules)" "write .gitmodules"

# ---- 2b. deny paths added (and approved) while an item waits for approval: the approval then refuses to merge
sed 's/^version: 1$/version: 1\napprovals:\n  merge: red/' "$H/sf.md" > "$H/red.md"; put_site_file "$A" "$H/red.md"; ok "a red-merge site file" $?
printf 'write docs/ap.txt\n' > "$H/deny-ops"; item ap1
python3 -I tests/deny_build.py "$A" >"$H/out" 2>&1; [ $? = 1 ] && grep -q '"held_reason": "needs-approval"' "$S/items/ap1/journal.json"
ok "an allowed change waits for approval" $?
sed 's#^- infra/\*\*$#- infra/**\n- docs/**#' "$H/red.md" > "$H/red2.md"; put_site_file "$A" "$H/red2.md" && bin/site-approve "$A" ap1 >/dev/null
ok "docs/** is added (approved), then the item is approved" $?
rm -f "$H/deny-ops"; python3 -I bin/site-run "$A" ap1 >"$H/out" 2>&1; rc=$?
[ $rc = 1 ] && ! merged ap1 && grep -q '"held_reason": "stuck"' "$S/items/ap1/journal.json" \
  && grep -qF -- '- outcome: held: not finished: The change touches paths' "$S"/items/ap1/runs/ap1-2*.md \
  && grep -qF 'docs/ap.txt (matches docs/**)' "$S"/items/ap1/runs/ap1-2*.md
ok "the approval refuses to merge: held stuck naming docs/ap.txt; nothing merged" $?
dprop ap1 docs/ap.txt; ok "...and docs/ap.txt is a denied-path proposal" $?
put_site_file "$A" "$H/sf.md"

# ---- 3. an area's deny paths can't loosen the floor: no '!', and the floor holds with no deny paths at all
sed 's#^- infra/\*\*$#- !factory.md#' "$H/sf.md" > "$H/neg.md"
python3 -I bin/recipe-check --stdin "$A" < "$H/neg.md" >"$H/rc" 2>&1; [ $? = 1 ] && grep -q "only add" "$H/rc"; ok "recipe-check refuses a '!' deny path" $?
sed '/^## Deny paths$/,/^- infra/d' "$H/sf.md" > "$H/none.md"; put_site_file "$A" "$H/none.md"; ok "a site file with no deny paths" $?
denied "no deny paths: the floor still holds" d12 "- factory.md (matches factory.md)" "write factory.md"

# ---- 4. an unknown core term: recipe-check and site-run both refuse; nothing runs
sed 's/^- Word: item = ticket$/- Word: ticket = story/' "$H/sf.md" > "$H/bad.md"
python3 -I bin/recipe-check --stdin "$A" < "$H/bad.md" >"$H/rc" 2>&1; [ $? = 1 ] && grep -q "'ticket' is not a core term" "$H/rc"
ok "recipe-check refuses an unknown core term" $?
commit_site_file "$A" "$H/bad.md"; approved_before "$A"; rm -f "$H/deny-ops"; item u1
python3 -I bin/recipe-check "$A" >/dev/null 2>&1; a=$?
python3 -I bin/site-run "$A" >"$H/sr" 2>&1; b=$?
[ $a = 1 ] && [ $b = 2 ] && grep -q "'ticket' is not a core term" "$H/sr" && [ -f "$S/inbox/u1.md" ]; ok "site-run refuses it too (exit 2), the item stays in inbox/" $?
rm -f "$S/inbox/u1.md"; put_site_file "$A" "$H/sf.md"

# ---- 5. the area's words are shown: dashboard, board, messages (display only; events keep the core words)
python3 -I - "$ROOT" "$S" "$A" <<'PY'; ok "words.json from the approved file; dashboard, board and message show 'ticket'" $?
import importlib.machinery, importlib.util, json, os, sys
root, S, A = sys.argv[1:]
def load(n, p):
    loader = importlib.machinery.SourceFileLoader(n, root + p)
    s = importlib.util.spec_from_loader(n, loader); m = importlib.util.module_from_spec(s); loader.exec_module(m); return m
assert json.load(open(S + "/words.json")) == {"item": "ticket", "merge": "ship"}
notify, board, rq = load("notify", "/lib/notify.py"), load("board", "/lib/board.py"), load("review_queue", "/lib/review_queue.py")
assert notify.area_words(S) == {"item": "ticket", "merge": "ship"}
text = notify.Event("test", "d1", "held", "stuck", item_word=notify.area_words(S)["item"]).text()
assert text.startswith("test: ticket d1 held (stuck)"), text
assert notify.Event("test", "d1", "held", "stuck").text().startswith("test: d1 held"), "no word: unchanged"
assert notify.Event("test", "d1", "held", "stuck", item_word="a\nb").text().startswith("test: d1 held"), "a bad word is not shown"
st = rq.site_state("test", S)
assert st["words"]["item"] == "ticket" and board.render("test", st).splitlines()[0] == "Board: test (ticket ids)", board.render("test", st)
os.chdir(A)  # the dashboard reads the area holding the current folder
dash = load("dash", "/bin/factory-dashboard")
d = dash.build_state()
assert d["item_word"] == "ticket" and any(l["label"] == "Checking ticket" for l in d["lanes"]), d["lanes"]
# words per area (by its id): another area's events (same label, another id) show the core words, never this area's
aid = open(S + "/id").read().strip()
assert rq.read_all()["words"] == {aid: {"item": "ticket", "merge": "ship"}}, rq.read_all()["words"]
other = "f" * 32
with open(os.environ["AGENT_FACTORY_HOME"] + f"/events/{other}.jsonl", "w") as f:
    f.write(json.dumps({"time": "2026-12-17T00:00:00Z", "site": "test", "area": other, "item": "o1", "stage": "queued"}) + "\n")
assert dash.build_state(f"test ({other[:6]})")["item_word"] == "item"
assert dash.build_state(f"test ({aid[:6]})")["item_word"] == "ticket"
open(S + "/words.json", "w").write('{"item": "x y\\n"}')  # a bad file: the core words show, nothing breaks
assert notify.area_words(S) == {} and dash.build_state()["item_word"] == "item"
PY
grep -q "ticket" "$H/events/$(cat "$S/id").jsonl"; [ $? = 1 ]; ok "events keep the core words" $?
grep -q ": ticket d" "$S/notify.log"; ok "the held message (notify.log) shows the area's word" $?
exit $fail
