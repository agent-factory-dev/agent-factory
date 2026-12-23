#!/usr/bin/env bash
# lib/scan.py, the last check before a push: every commit, message, file name, author and pull request text is searched for secrets.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# ---- the scan itself, on a real repo: per commit; \x01/\x02 bytes in a message or a file hide nothing; quoted names
python3 -I - "$ROOT" "$H/scanrepo" <<'PY'; ok "lib/scan.py: every commit; control bytes in a message or file, odd file names, authors, PR text" $?
import importlib.util, os, subprocess, sys
s = importlib.util.spec_from_file_location("scan", sys.argv[1] + "/lib/scan.py"); scan = importlib.util.module_from_spec(s); s.loader.exec_module(scan)
r = sys.argv[2]
env = {**os.environ, "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "C", "GIT_COMMITTER_EMAIL": "c@x"}
def g(*a, input=None):
    return subprocess.run(["git", "-C", r, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *a], input=input, capture_output=True, check=True, env=env).stdout
subprocess.run(["git", "init", "-q", "-b", "main", r], check=True)
open(f"{r}/a", "w").write("base\n"); g("add", "a"); g("commit", "-qm", "base"); base = g("rev-parse", "HEAD").decode().strip()
tok = "ghp_" + "c" * 30
open(f"{r}/b", "w").write("x\n"); g("add", "b"); g("commit", "-q", "-m", "m\x01y\x02\nsee " + tok)      # control bytes, then a secret, in a message
open(f"{r}/c", "w").write("one \x01 two \x02\nkey " + tok + "\n"); g("add", "c"); g("commit", "-qm", "c")  # and in a file
for name in ("t\tghp_" + "d" * 30, 'q"ghp_' + "e" * 30, "n\nghp_" + "f" * 30, "empty"):                      # names git quotes; an empty file
    open(os.path.join(r, name), "w").write("" if name == "empty" else "ok\n")
g("add", "-A"); g("commit", "-qm", "names")
open(f"{r}/c", "w").write("clean\n"); g("add", "c"); g("commit", "-qm", "remove the secret again")
tip = g("rev-parse", "HEAD").decode().strip()
f = scan.findings(g, tip, [base], home="/nonexistent-home", extra=(("PR body", "https://u:hunter22" + "@" + "x.org/"),))
txt = "\n".join(f)
assert any(x.startswith("secret (github token): commit ") and "message:" in x for x in f), txt
assert any(x.startswith("secret (github token): c:2 (commit ") for x in f), txt
for name in ("t\tghp_" + "d" * 30, 'q"ghp_' + "e" * 30, "n\nghp_" + "f" * 30):
    assert f"secret (github token): {name} (file name)" in f, (name, txt)
assert "secret (password in a url): PR body:1" in f, txt
assert not any("commit " + base[:10] in x for x in f), txt  # what origin has is not scanned
env["GIT_COMMITTER_NAME"] = "/home/bot"; g("commit", "-q", "--allow-empty", "-m", "e")
assert any(x.endswith("committer:1") and x.startswith("home path: commit ") for x in scan.findings(g, "HEAD", [base], home="/nonexistent-home"))
assert scan.findings(g, base, [], home="/nonexistent-home") == []
try:
    scan.findings(lambda *a, input=None: b"not a sha\n", "t")
    raise SystemExit("no ScanError on a bad rev-list")
except scan.ScanError:
    pass
PY
exit $fail
