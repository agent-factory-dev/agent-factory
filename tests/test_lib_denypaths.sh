#!/usr/bin/env bash
# lib/denypaths.py, the paths a change may not touch: globs, links into them, submodules.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# ---- the globs, and fail closed
python3 -I - "$ROOT" <<'PY'; ok "globs: anchored, * within one name, ** any folders, any case, Unicode; a list or a git that cannot be read raises" $?
import importlib.util, sys
s = importlib.util.spec_from_file_location("denypaths", sys.argv[1] + "/lib/denypaths.py"); d = importlib.util.module_from_spec(s); s.loader.exec_module(d)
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
# fail closed: a file list that cannot be read, or a git that fails, raises (never passes)
for raw in (b":100644 100644 x\0", b"garbage\0path\0", b":100644 100644 a b M\0\0"):
    try:
        d.problems(lambda *a, raw=raw: raw, "b", "r", ["x"]); raise AssertionError(raw)
    except d.DenyError:
        pass
def broken(*a):
    raise RuntimeError("git failed")
try:
    d.problems(broken, "b", "r", ["x"]); raise AssertionError("passed")
except RuntimeError as e:
    assert "git failed" in str(e)
assert d.problems(lambda *a: b"", "b", "r", ["x"]) == []
# a path is shown as fixed printable text (a builder-chosen name cannot add a line)
assert d._shown("a\nSEND\u00e9") == "a\\x0aSEND\\xc3\\xa9"
PY

# ---- the check on a real repo: links (fail closed, resolved as the disk would), submodules never hidden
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
exit $fail
