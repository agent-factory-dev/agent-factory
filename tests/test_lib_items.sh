#!/usr/bin/env bash
# lib/items.py remove_tree, which removes the folder a session wrote in.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

python3 -I - "$ROOT" "$H/rt" <<'PY'; ok "items.remove_tree removes a tree with an unreadable folder, never raises" $?
import importlib.util, os, sys
root, d = sys.argv[1:]
s = importlib.util.spec_from_file_location("items", f"{root}/lib/items.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
os.makedirs(f"{d}/a/b"); open(f"{d}/a/b/f", "w").write("x"); os.chmod(f"{d}/a/b", 0); os.chmod(f"{d}/a", 0o500)
m.remove_tree(d)
assert not os.path.lexists(d)
PY
python3 -I - "$ROOT" "$H/rt2" <<'PY'; ok "items.remove_tree never changes a file outside the tree through a link" $?
import importlib.util, os, stat, sys
root, d = sys.argv[1:]
s = importlib.util.spec_from_file_location("items", f"{root}/lib/items.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
os.makedirs(f"{d}/w/d"); t = f"{d}/target"; open(t, "w").write("x"); os.chmod(t, 0o644)
os.symlink(t, f"{d}/w/d/l"); os.chmod(f"{d}/w/d", 0o555)
m.remove_tree(f"{d}/w")
assert stat.S_IMODE(os.stat(t).st_mode) == 0o644 and not os.path.lexists(f"{d}/w")
PY
exit $fail
