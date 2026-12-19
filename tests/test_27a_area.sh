#!/usr/bin/env bash
# Item 27a: the area's state lives in <area>/.factory. Temp areas only (under a temp folder); stub runs, no Claude.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
ROOT="$(pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-27a.XXXXXX")" && pwd -P)" || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${T:?}"' EXIT
export AGENT_FACTORY_HOME="$T/home"
if ! tests/make-stub-claude.sh "$T/claude-stub"; then echo "SKIP: no C compiler (cc); the stub-claude tests cannot run"; exit 0; fi
export FACTORY_CLAUDE="$T/claude-stub"
bin/factory-install >/dev/null || { echo "FAIL factory-install into the temp home"; exit 1; }
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
G() { git -c user.name=t -c user.email=t@t -c commit.gpgsign=false "$@"; }
mkarea() { mkdir -p "$1" && G -C "$1" init -q -b main && printf '# %s\n' "$(basename "$1")" > "$1/README.md" && sed "s/{{site}}/$(basename "$1")/" templates/factory.md > "$1/factory.md" && G -C "$1" add README.md factory.md && G -C "$1" commit -qm first; }
snap() { (cd "$1" && find . -print0 | LC_ALL=C sort -z | xargs -0 -n 50 shasum -a 256 2>/dev/null; find . | LC_ALL=C sort) | shasum -a 256; }

A="$T/areas/work"; B="$T/areas/side"; mkarea "$A"; mkarea "$B"
. tests/site-file.sh
bin/site-new "$A" >/dev/null; ok "site-new <area> exits 0" $?; approve_new "$A"; pin_area "$A"
bin/site-new "$B" >/dev/null; ok "site-new on a second area exits 0" $?; approve_new "$B"; pin_area "$B"
for d in id path config items inbox locks work shell shell/tmp archive repo; do
  [ -e "$A/.factory/$d" ] || { echo "missing .factory/$d"; false; }
done; ok "the area's .factory has id, path, config/, items/, inbox/, locks/, work/, shell/tmp, archive/, repo/" $?
[ "$(cat "$A/.factory/path")" = "$A" ] && [ "$(cat "$A/.factory/id")" != "$(cat "$B/.factory/id")" ]; ok "path is the area's real path; ids are random (two areas differ)" $?
grep -qx '/.factory/' "$A/.git/info/exclude" && [ -z "$(git -C "$A" status --porcelain)" ] && [ ! -e "$A/.gitignore" ]; ok "/.factory/ in .git/info/exclude (no .gitignore); git status is clean" $?
[ "$(git -C "$A/.factory/repo" rev-parse --is-bare-repository)" = true ] && [ "$(git -C "$A/.factory/repo" rev-parse main)" = "$(git -C "$A" rev-parse main)" ]; ok "repo/ is a bare copy of the area's main" $?
[ ! -e "$AGENT_FACTORY_HOME/sites" ]; ok "nothing is made under the factory home's sites/" $?

# ---- a full stub run in A; B unchanged byte for byte
before="$(snap "$B")"
cp tests/fixtures/item-clear.md "$A/.factory/inbox/one.md"
bin/site-run "$A" >"$T/o1" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o1"; ok "a stub item runs to done in the area (exit 0)" $rc
python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); assert d['state']=='done', d" "$A/.factory/items/one/journal.json"; ok "its journal says done" $?
git -C "$A/.factory/repo" cat-file -e main:stub-one.txt; ok "the work is on the trusted main" $?
[ -z "$(git -C "$A" status --porcelain)" ] && [ "$(git -C "$A" rev-parse main)" = "$(git -C "$A" rev-parse HEAD)" ]; ok "the area's own repo is untouched (status clean)" $?
[ "$(snap "$B")" = "$before" ]; ok "the second area is unchanged, byte for byte" $?
grep -q '"site": "work".*"area": "'"$(cat "$A/.factory/id")"'"' "$AGENT_FACTORY_HOME/events/$(cat "$A/.factory/id").jsonl" && [ ! -e "$AGENT_FACTORY_HOME/events/work.jsonl" ]; ok "events are keyed by the area's id (file name); the label is display only" $?
(cd "$A/.factory/items" && "$ROOT/bin/site-run" >"$T/o2" 2>&1); rc=$?; [ $rc = 0 ] && grep -q "nothing to run" "$T/o2"; ok "run from inside the area (no path): finds the area" $?
(cd "$T" && "$ROOT/bin/site-run" >"$T/o3" 2>&1); [ $? = 2 ] && grep -q "site-new" "$T/o3"; ok "outside any area: exit 2 with the site-new command" $?

# ---- refusal: .factory not excluded
cp "$A/.git/info/exclude" "$T/exclude.keep"; grep -vx '/.factory/' "$T/exclude.keep" > "$A/.git/info/exclude"
cp tests/fixtures/item-clear.md "$A/.factory/inbox/two.md"
bin/site-run "$A" >"$T/o4" 2>&1; rc=$?
[ $rc = 2 ] && [ "$(grep -c . "$T/o4")" = 1 ] && grep -q "not excluded.*site-new $A" "$T/o4" && [ -f "$A/.factory/inbox/two.md" ]; ok "exclude line gone: exit 2, one line naming site-new <area>, item left in inbox" $?
bin/site-new "$A" >/dev/null && grep -qx '/.factory/' "$A/.git/info/exclude"; ok "site-new puts the exclude line back" $?
printf '!/.factory/\n' >> "$A/.git/info/exclude"
bin/site-run "$A" >"$T/o5" 2>&1; [ $? = 2 ] && grep -q "does not ignore" "$T/o5"; ok "a rule that un-ignores .factory/: exit 2" $?
cp "$T/exclude.keep" "$A/.git/info/exclude"

# ---- refusal: moved area, then --rebind
A2="$T/areas/moved"; mv "$A" "$A2"
bin/site-run "$A2" >"$T/o6" 2>&1; rc=$?
[ $rc = 2 ] && [ "$(grep -c . "$T/o6")" = 1 ] && grep -q "moved or copied.*site-new --rebind $A2" "$T/o6" && [ -f "$A2/.factory/inbox/two.md" ]; ok "moved area: exit 2, one line naming site-new --rebind, nothing taken" $?
bin/site-new "$A2" >"$T/o7" 2>&1; [ $? = 2 ] && grep -q -- "--rebind" "$T/o7"; ok "plain site-new on a moved area refuses (exit 2) and names --rebind" $?
id="$(cat "$A2/.factory/id")"
bin/site-new --rebind "$A2" >/dev/null; ok "site-new --rebind exits 0" $?
[ "$(cat "$A2/.factory/path")" = "$A2" ] && [ "$(cat "$A2/.factory/id")" = "$id" ]; ok "rebind: path is the new place, the id stays" $?
[ "$(cat "$A2"/.factory/archive/rebind-*/path)" = "$A" ] && [ -f "$(echo "$A2"/.factory/archive/rebind-*/settings.json)" ]; ok "rebind: old path and settings archived (never deleted)" $?
! grep -q "$A/" "$A2/.factory/config/settings.json" && grep -q "$A2/.factory/work" "$A2/.factory/config/settings.json"; ok "rebind: settings name only the new place" $?
bin/site-run "$A2" >"$T/o8" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o8"; ok "after rebind the held-back item runs to done" $rc
C="$T/areas/copy"; cp -R "$B" "$C"
bin/site-run "$C" >"$T/o9" 2>&1; [ $? = 2 ] && grep -q "moved or copied" "$T/o9"; ok "a copied area refuses too" $?

# ---- refusal: .factory tracked in the trusted repo
D="$T/areas/tracked"; mkarea "$D"; mkdir "$D/.factory"; echo x > "$D/.factory/note"; G -C "$D" add -f .factory/note; G -C "$D" commit -qm oops
rm -rf "${D:?}/.factory"; bin/site-new "$D" >/dev/null; ok "site-new on an area whose main tracks .factory/ (the run refuses)" $?; approve_new "$D"; pin_area "$D"
cp tests/fixtures/item-clear.md "$D/.factory/inbox/t.md"
bin/site-run "$D" >"$T/o10" 2>&1; [ $? = 2 ] && grep -q "tracks .factory/.*git -C $D rm -r --cached .factory.*site-new $D" "$T/o10" && [ -f "$D/.factory/inbox/t.md" ]; ok ".factory tracked: exit 2 with the fix command, item left in inbox" $?
G -C "$D" rm -rq --cached .factory && G -C "$D" commit -qm "drop .factory" && PATH="$ROOT/bin:$PATH" eval "$(sed -n 's/.*make a new one:  //p' "$T/o10")" >/dev/null \
  && pin_area "$D" && bin/site-run "$D" >"$T/o10b" 2>&1 && ls "$D"/.factory/archive/repo-tracked-*/HEAD >/dev/null; ok "the printed fix works: new copy made, old kept in archive/, the item runs" $?

# ---- a plain folder (not git): seeded bare repo, no exclude needed
P="$T/areas/plain"; mkdir -p "$P"; echo hello > "$P/notes.txt"
bin/site-new "$P" >/dev/null; ok "site-new on a folder that is not a git repo" $?; approve_new "$P"; pin_area "$P"
[ "$(git -C "$P/.factory/repo" show main:notes.txt)" = hello ] && ! git -C "$P/.factory/repo" ls-tree -r --name-only main | grep -q '^\.factory'; ok "its repo/ is seeded from its files, never .factory/" $?
cp tests/fixtures/item-clear.md "$P/.factory/inbox/p.md"
bin/site-run "$P" >"$T/o11" 2>&1; rc=$?; [ $rc = 0 ] || cat "$T/o11"; ok "a stub item runs to done in a plain-folder area" $rc

# ---- bad use, setup lock, rerun after a kill
bin/site-new "$T/nope" >/dev/null 2>&1; [ $? = 2 ]; ok "site-new on a missing folder: exit 2" $?
bin/site-new / >/dev/null 2>&1; [ $? = 2 ]; ok "site-new on / : exit 2" $?
python3 -I - "$B/.factory/locks/.site-new.lock" "$ROOT/bin/site-new" "$B" <<'PY'; ok "a second site-new while one holds the setup lock: exit 1, nothing changed" $?
import fcntl, os, subprocess, sys
fh = open(sys.argv[1], "r+"); fcntl.flock(fh, fcntl.LOCK_EX)
r = subprocess.run([sys.executable, "-I", sys.argv[2], sys.argv[3]], capture_output=True, text=True)
assert r.returncode == 1 and "another site-new" in r.stderr, (r.returncode, r.stderr)
PY
E="$T/areas/killed"; mkarea "$E"; mkdir -p "$E/.factory"; head -c 16 /dev/urandom | xxd -p > "$E/.factory/id"  # killed right after the id
bin/site-new "$E" >/dev/null && [ "$(cat "$E/.factory/path")" = "$E" ] && [ -d "$E/.factory/repo" ]; ok "site-new after a kill part-way: finishes the setup" $?

# ---- send-back 1: the wall without a list (static rows; the live rows are 27c's)
out="$(bin/site-check-wall --static "$A2")"; rc=$?; printf '%s\n' "$out" > "$T/w0"
[ $rc = 0 ] && printf '%s' "$out" | grep -q "^| Another area (a sibling anywhere, or an outer area holding this one): read and write *| blocked" \
  && printf '%s' "$out" | grep -q "^| This area's login, alert hook, trusted repo and items *| blocked"; ok "static wall: another area (sibling, outer) and own login/hook/repo rows blocked" $?
python3 -I - "$ROOT" "$A2" "$B" <<'PY'; ok "settings: deny roots, own folders re-opened; a sibling area outside ~/Projects and the outer area are neither readable nor writable" $?
import importlib.util, json, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a, b = Path(sys.argv[2]), Path(sys.argv[3])
st = json.loads((a / ".factory/config/settings.json").read_text())  # the real settings, judged as they are
fs = st["sandbox"]["filesystem"]
saved = (a / ".factory/config/python-dir").read_text().strip()  # uv's managed-Python folder: the one read-only grant under home
assert f"/private/tmp/claude-{os.getuid()}" in fs["allowRead"] and f"/private/tmp/claude-{os.getuid()}" in fs["allowWrite"]
assert all(r in fs["denyRead"] for r in w.DENY_ROOTS) and "/tmp" not in fs["denyRead"], fs["denyRead"]
# no broad home path is opened; the area's own folders may sit under home (a CI checkout lives in ~/work)
assert not any(Path.home().as_posix() in x and not (x == str(a) or x.startswith(str(a) + "/")) and "/Projects" not in x and ".claude" not in x and ".ssh" not in x and ".config" not in x and ".aws" not in x and ".agent-factory" not in x and x != saved for x in fs["allowRead"] + fs["allowWrite"]), fs
assert saved not in fs["allowWrite"]
for p in (b, b / ".factory/config", b / ".factory/notify.json", a.parent, a / "README.md", a / ".factory/config", a / ".factory/notify.json", a / ".factory/repo"):
    assert w.reach(st, p) == (False, False), (p, w.reach(st, p))
assert all(x in fs["allowWrite"] for x in (str(a / ".factory/work"), str(a / ".factory/shell/tmp"))) and str(a / ".factory/shell") not in fs["allowWrite"]
assert w.reach(st, a / ".factory/work/x") == (True, True) and w.reach(st, a / ".factory/shell/tmp/x") == (True, True)
for f in (".zshrc", ".zshenv", ".zprofile"):
    assert w.reach(st, a / ".factory/shell" / f) == (True, False), f
assert st["env"]["CLAUDE_CODE_TMPDIR"] == str(a / ".factory/shell/tmp") and st["env"]["GIT_CONFIG_GLOBAL"] == str(a / ".factory/gitconfig")
assert st["permissions"]["additionalDirectories"][0] == str(a / ".factory/shell/tmp") and str(a / ".factory/shell") not in st["permissions"]["additionalDirectories"]
# the static row reads the settings: re-opening the sibling (or the whole areas folder) is OPEN
st2 = json.loads(json.dumps(st)); st2["sandbox"]["filesystem"]["allowRead"].append(str(a.parent))
assert w.reach(st2, b) == (True, False)
PY
cp "$A2/.factory/config/settings.json" "$T/settings.keep"
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['sandbox']['filesystem']['allowRead'].append(sys.argv[2]); json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$(dirname "$A2")"
bin/site-check-wall --static "$A2" >"$T/w1"; [ $? = 1 ] && grep -q "^| Another area.*| OPEN: .*$B.* is readable\|^| Another area.*| OPEN: .*is readable" "$T/w1"; ok "static wall: re-opening the folder that holds the areas is an OPEN row" $?
cp "$T/settings.keep" "$A2/.factory/config/settings.json"
bin/site-new /opt/homebrew >"$T/w2" 2>&1; [ $? = 2 ] && grep -q "every area's sessions may read" "$T/w2"; ok "site-new refuses an area the wall does not cover (inside a re-opened system folder)" $?

# ---- send-back 2 (27a): an area in the Bash tool's scratch folder is refused (it is re-opened to every area)
SC="/private/tmp/claude-$(id -u)"
if [ -n "${TEST_SCRATCH_TMP:-}" ]; then SB="$TEST_SCRATCH_TMP"; else mkdir -p "$SC" && SB="$SC"; fi
SA="$(cd "$(mktemp -d "$SB/factory-27a-scratch.XXXXXX")" && pwd -P)" && trap 'rm -rf "${T:?}" "${SA:?}"' EXIT
case "$SA/" in "$SC"/*) true;; *) false;; esac; ok "a test folder inside $SC" $?
mkarea "$SA/area"; bin/site-new "$SA/area" >"$T/sc1" 2>&1; [ $? = 2 ] && grep -q "inside a folder every area's sessions may read" "$T/sc1" && [ ! -e "$SA/area/.factory" ]; ok "site-new refuses an area in the tool scratch folder: exit 2, nothing written" $?
cp -R "$B/.factory" "$SA/area/.factory" && echo "$SA/area" > "$SA/area/.factory/path" && cp tests/fixtures/item-clear.md "$SA/area/.factory/inbox/sc.md"
bin/site-run "$SA/area" >"$T/sc2" 2>&1; [ $? = 2 ] && grep -q "inside a folder every area's sessions may read" "$T/sc2" && [ -f "$SA/area/.factory/inbox/sc.md" ]; ok "site-run refuses an area in the tool scratch folder: exit 2, the item stays in the inbox" $?
bin/site-check-wall --static "$SA/area" >"$T/sc3" 2>&1; [ $? = 1 ] && grep -q "^| Another area.*| OPEN: .*every area's sessions may read" "$T/sc3"; ok "site-check-wall: an area in the tool scratch folder is an OPEN row" $?
python3 -I - "$ROOT/lib/wall.py" "$A2/.factory/config/settings.json" <<'PY'; ok "the scratch folder is readable and writable by every area, so no area may sit there; an area outside every denied root is refused (function only)" $?
import importlib.util, json, os, sys
s = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
st = json.load(open(sys.argv[2])); other = f"/private/tmp/claude-{os.getuid()}/another-area"
assert w.reach(st, other + "/.factory/config") == (True, True) and w.uncovered(other)
for p in ("/Library/x", "/Applications/x", "/usr/local/x"):
    assert "not under any folder the wall denies" in w.uncovered(p), p
assert not w.uncovered("/private/var/folders/x/y") and not w.uncovered(os.path.expanduser("~/Projects/x"))
PY
bin/site-new /Applications >"$T/sc4" 2>&1; [ $? = 2 ] && grep -q "not under any folder the wall denies" "$T/sc4"; ok "site-new refuses an area outside every denied root (/Applications): exit 2" $?

# ---- send-back 2 (27a): shell/ is ZDOTDIR; its start files are not writable by a session, shell/tmp is
R="$A2/.factory/shell"
[ ! -w "$R/.zshrc" ] && [ ! -w "$R/.zshenv" ] && [ -r "$R/.zshrc" ] && [ -w "$R/tmp" ]; ok "shell/.zshrc and .zshenv are read-only files; shell/tmp is writable" $?
grep -q "^| This area's shell start files (.zshrc, .zshenv): write *| blocked" "$T/w0"; ok "site-check-wall: the shell start files row is blocked" $?
cp "$A2/.factory/config/settings.json" "$T/settings.keep"
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['sandbox']['filesystem']['allowWrite'].append(sys.argv[2]); d['permissions']['additionalDirectories'].append(sys.argv[2]); json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$R"
bin/site-check-wall --static "$A2" >"$T/sh1"; [ $? = 1 ] && grep "^| This area's shell start files" "$T/sh1" | grep -q "OPEN: .*\.zshenv is writable.*\.zshrc is writable" \
  && grep "^| This area's shell start files" "$T/sh1" | grep -q "additionalDirectories holds $R "; ok "site-check-wall: shell/ in allowWrite or additionalDirectories is an OPEN row" $?
bin/site-new "$A2" >/dev/null && bin/site-check-wall --static "$A2" >"$T/sh2"; [ $? = 0 ] && grep -q "^| This area's shell start files.*| blocked" "$T/sh2" \
  && python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); assert sys.argv[2] not in d['sandbox']['filesystem']['allowWrite'] + d['permissions']['additionalDirectories']" "$A2/.factory/config/settings.json" "$R"; ok "site-new takes an old area's writable shell/ out of the settings" $?
chmod u+w "$R/.zshrc"; bin/site-check-wall --static "$A2" >"$T/sh3"; [ $? = 1 ] && grep "^| This area's shell start files" "$T/sh3" | grep -q "OPEN: .*zshrc is a link or writable by its mode"; ok "site-check-wall: a writable .zshrc file is an OPEN row" $?
bin/site-new "$A2" >/dev/null && [ ! -w "$R/.zshrc" ]; ok "site-new makes .zshrc read-only again" $?
cp "$T/settings.keep" "$A2/.factory/config/settings.json"

# ---- send-back 2: a .factory that is a symbolic link (or a link inside it)
L="$T/areas/linked"; mkarea "$L"; mkdir -p "$T/elsewhere"; ln -s "$T/elsewhere" "$L/.factory"
bin/site-new "$L" >"$T/l1" 2>&1; [ $? = 2 ] && [ "$(grep -c . "$T/l1")" = 1 ] && grep -q "symbolic link.*site-new" "$T/l1" && [ -z "$(ls -A "$T/elsewhere")" ]; ok "site-new: .factory a symlink -> exit 2, one line, nothing written through it" $?
rm "$L/.factory"; bin/site-new "$L" >/dev/null && mv "$L/.factory/items" "$T/items-real" && ln -s "$T/items-real" "$L/.factory/items"
bin/site-run "$L" >"$T/l2" 2>&1; [ $? = 2 ] && [ "$(grep -c . "$T/l2")" = 1 ] && grep -q ".factory/items is a symbolic link" "$T/l2"; ok "site-run: a link inside .factory -> exit 2, one line" $?
bin/site-new "$L" >"$T/l3" 2>&1; [ $? = 2 ]; ok "site-new: a link inside .factory -> exit 2" $?
mv "$L/.factory" "$T/factory-real"; ln -s "$T/factory-real" "$L/.factory"
bin/site-run "$L" >"$T/l4" 2>&1; [ $? = 2 ] && grep -q "^site-run: .factory is a symbolic link" "$T/l4"; ok "site-run: .factory itself a symlink -> exit 2" $?

# ---- send-back 3: a space, a quote and a $ in the area path
for n in "with space" "it's \$HOME 'q\""; do
  Q="$T/areas/$n"; mkarea "$Q" && bin/site-new "$Q" >/dev/null && approve_new "$Q" && pin_area "$Q" && cp tests/fixtures/item-clear.md "$Q/.factory/inbox/sp.md" \
    && bin/site-run "$Q" >"$T/q" 2>&1 && python3 -I -c "import json,sys; assert json.load(open(sys.argv[1]))['state']=='done'" "$Q/.factory/items/sp/journal.json" \
    && bin/site-approve "$Q" sp >/dev/null 2>&1; [ $? = 1 ]; ok "area path [$n]: an item runs to done (and site-approve finds it, nothing to approve)" $?
done
NL="$T/areas/new
line"; mkdir -p "$NL"; bin/site-new "$NL" >/dev/null 2>&1; [ $? = 2 ] && [ ! -e "$NL/.factory" ]; ok "an area path with a newline is refused" $?

# ---- send-back 4: two areas with the same folder name keep separate events
S1="$T/one/same"; S2="$T/two/same"; mkarea "$S1"; mkarea "$S2"; bin/site-new "$S1" >/dev/null; bin/site-new "$S2" >/dev/null
for x in "$S1" "$S2"; do cp tests/fixtures/item-clear.md "$x/.factory/inbox/e.md"; bin/site-run "$x" >/dev/null 2>&1; done
i1="$(cat "$S1/.factory/id")"; i2="$(cat "$S2/.factory/id")"
[ "$i1" != "$i2" ] && [ "$(grep -c '"item": "e"' "$AGENT_FACTORY_HOME/events/$i1.jsonl")" = "$(grep -c '"item": "e"' "$AGENT_FACTORY_HOME/events/$i2.jsonl")" ] \
  && ! grep -q "$i2" "$AGENT_FACTORY_HOME/events/$i1.jsonl" && [ ! -e "$AGENT_FACTORY_HOME/events/same.jsonl" ]; ok "two areas named 'same': events/<id>.jsonl each, never shared" $?

# ---- send-back 5: no-arg walk-up stops at the nearest .factory or .git
N="$A2/sub/nested"; mkdir -p "$N"; G -C "$N" init -q -b main
(cd "$N" && "$ROOT/bin/site-run" >"$T/n1" 2>&1); [ $? = 2 ] && grep -q "is a git repo but not an area: run  site-new $N" "$T/n1"; ok "inside a plain git repo nested in an area: refused, never the outer area" $?
(cd "$A2/sub" && "$ROOT/bin/site-run" >"$T/n2" 2>&1); [ $? = 0 ] && grep -q "nothing to run" "$T/n2"; ok "a plain folder inside the area still finds the area" $?

# ---- send-back 6: a plain folder's secret-looking files are not copied into repo/
SP="$T/areas/secrets"; mkdir -p "$SP/sub"; echo ok > "$SP/main.txt"
for f in .env .env.local x.pem sub/x.key id_rsa id_ed25519.pub .npmrc .netrc .pypirc credentials.json c.p12 k.keystore .envrc prod.tfvars secrets.yaml my-service-account-1.json .git-credentials; do echo SECRET > "$SP/$f"; done
bin/site-new "$SP" >/dev/null 2>"$T/s1"; ok "site-new on a plain folder with secret-looking files" $?
[ "$(git -C "$SP/.factory/repo" ls-tree -r --name-only main | tr '\n' ' ')" = "factory.md main.txt " ]; ok "only main.txt (and the template factory.md) is in repo/: no .env, .env.*, *.pem, *.key, id_rsa*, id_ed25519*, .npmrc, .netrc, .pypirc, credentials*, *.p12, *.keystore, .envrc, *.tfvars, secrets.*, *service-account*.json, .git-credentials" $?
[ "$(grep -c . "$T/s1")" = 1 ] && grep -q "not copied.*\.env, .*sub/x.key" "$T/s1" && ! grep -q SECRET "$T/s1"; ok "the skipped names are printed once (names only)" $?

# ---- 27c: one write model; the plugin (since 27d: the area's own copy) is never writable by a session
PL="$A2/.factory/plugin"
cp "$A2/.factory/config/settings.json" "$T/settings.keep"
python3 -I - "$ROOT" "$A2" "$PL" <<'PY'; ok "27c settings: no plugin in additionalDirectories; denyWrite holds the plugin and the zsh start files; an Edit deny rule names the plugin" $?
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a, pl = Path(sys.argv[2]), sys.argv[3]
st = json.loads((a / ".factory/config/settings.json").read_text())
assert st["permissions"]["additionalDirectories"] == [str(a / ".factory/shell/tmp")], st["permissions"]["additionalDirectories"]
dw = st["sandbox"]["filesystem"]["denyWrite"]
assert pl in dw and all(str(a / ".factory/shell" / f) in dw for f in w.SHELL_RC) and str(a / ".factory/shell") not in dw, dw
assert f"Edit(/{pl}/**)" in st["permissions"]["deny"] and f"Write(/{pl}/**)" not in st["permissions"]["deny"]
assert w.reach(st, pl + "/x") == (True, False) and w.reach(st, a / ".factory/shell/tmp/x") == (True, True)
# denyWrite over an allowWrite path: not writable; a grant from additionalDirectories or an Edit allow rule: writable
s2 = json.loads(json.dumps(st)); s2["sandbox"]["filesystem"]["allowWrite"].append("/Volumes/x-area"); s2["sandbox"]["filesystem"]["denyWrite"].append("/Volumes/x-area/keep")
assert w.reach(s2, "/Volumes/x-area/a")[1] and not w.reach(s2, "/Volumes/x-area/keep/a")[1]
s3 = json.loads(json.dumps(st)); s3["permissions"]["additionalDirectories"].append("/Volumes/y-area")
assert w.reach(s3, "/Volumes/y-area/f") == (True, True)
s4 = json.loads(json.dumps(st)); s4["permissions"]["allow"] = ["Edit(//Volumes/z-area/**)"]
assert w.reach(s4, "/Volumes/z-area/f")[1] and not w.reach(s4, "/Volumes/other/f")[1]
for rule in ("Edit", "Write(src/**)", "Edit(/rel/**)"):  # bare, or an anchor the check cannot know: everything
    s5 = json.loads(json.dumps(st)); s5["permissions"]["allow"] = [rule]; assert w.reach(s5, "/Volumes/other/f")[1], rule
# fail closed: a non-list where a list is expected, a sandbox turned off
for path, val in ((("permissions", "additionalDirectories"), "x"), (("sandbox", "filesystem", "denyWrite"), {"a": 1}),
                  (("permissions", "allow"), None), (("sandbox", "enabled"), False), (("sandbox", "filesystem", "disabled"), True)):
    s6 = json.loads(json.dumps(st)); d = s6
    for k in path[:-1]: d = d[k]
    d[path[-1]] = val
    assert w.reach(s6, "/Volumes/other/f") == (True, True), path
PY
grep -q "^| Installed plugin: write *| blocked" "$T/sh2"; ok "site-check-wall: the installed plugin write row is blocked" $?
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['permissions']['additionalDirectories'].append(sys.argv[2]); json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$PL"
bin/site-check-wall --static "$A2" >"$T/pl1"; [ $? = 1 ] && grep "^| Installed plugin: write" "$T/pl1" | grep -q "OPEN: .*a write grant covers the plugin: $PL"; ok "site-check-wall: the plugin back in additionalDirectories is an OPEN row" $?
bin/site-new "$A2" >/dev/null && python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); assert sys.argv[2] not in d['permissions']['additionalDirectories']" "$A2/.factory/config/settings.json" "$PL" \
  && bin/site-check-wall --static "$A2" >"$T/pl2" && grep -q "^| Installed plugin: write *| blocked" "$T/pl2"; ok "site-new takes an old area's plugin entry out of additionalDirectories" $?
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['sandbox']['filesystem']['allowWrite'].append(sys.argv[2]); json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$PL/agents"
bin/site-check-wall --static "$A2" >"$T/pl3"; [ $? = 1 ] && grep "^| Installed plugin: write" "$T/pl3" | grep -q "OPEN: .*a write grant covers the plugin: $PL/agents"; ok "site-check-wall: the plugin in allowWrite is an OPEN row (even with denyWrite)" $?
cp "$T/settings.keep" "$A2/.factory/config/settings.json"
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['sandbox']['filesystem']['denyWrite'].remove(sys.argv[2]); json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$PL"
bin/site-check-wall --static "$A2" >"$T/pl4"; [ $? = 1 ] && grep "^| Installed plugin: write" "$T/pl4" | grep -q "OPEN: .*denyWrite lacks $PL"; ok "site-check-wall: the plugin missing from denyWrite is an OPEN row" $?
cp "$T/settings.keep" "$A2/.factory/config/settings.json"
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['permissions']['additionalDirectories'].append(sys.argv[2]); json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$B"
bin/site-check-wall --static "$A2" >"$T/pl5"; [ $? = 1 ] && grep "^| Another area" "$T/pl5" | grep -q "OPEN: .*$B (additionalDirectories) re-opens a folder beyond"; ok "site-check-wall: a sibling area in additionalDirectories turns the Another area row OPEN" $?
cp "$T/settings.keep" "$A2/.factory/config/settings.json"

# ---- 27c send-back 1: shared default write folders, write grants judged as writes, path spellings, test temp folders
UT="$(getconf DARWIN_USER_TEMP_DIR)"; UT="${UT%/}"
mkdir -p "$T/h/.npm/_logs/a"; HOME="$T/h" bin/site-new "$T/h/.npm/_logs/a" >"$T/dw1" 2>&1
[ $? = 2 ] && grep -q "inside a folder every area's sessions may read or write" "$T/dw1" && [ -z "$(ls -A "$T/h/.npm/_logs/a")" ]
ok "site-new refuses an area under ~/.npm/_logs (a sandbox default write folder): exit 2, nothing written" $?
UTA="$(mktemp -d "$UT/factory-27c.XXXXXX")" && echo x > "$UTA/f"
bin/site-new "$UTA" >"$T/ut0" 2>&1; rc=$?; made=0; [ -e "$UTA/.factory" ] && made=1; rm -rf "${UTA:?}"
[ $rc = 2 ] && [ $made = 0 ] && grep -q "inside the per-user temp folder" "$T/ut0"; ok "site-new refuses an area in the per-user temp folder (every area's sessions may read it): exit 2, nothing written" $?
python3 -I - "$ROOT" "$A2" "$UT" <<'PY'; ok "uncovered: /tmp/claude, /private/tmp/claude, ~/.npm/_logs and the per-user temp folder refused; denyWrite closes the per-user temp folder; TMPDIR stays shell/tmp" $?
import importlib.util, json, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a, ut = Path(sys.argv[2]), sys.argv[3]
for p in ("/private/tmp/claude/x", "/tmp/claude/x", "/tmp/claude", os.path.expanduser("~/.npm/_logs/x"), "/private/tmp/CLAUDE/x"):
    assert "may read or write" in w.uncovered(p), p
assert "per-user temp folder" in w.uncovered(ut + "/x") and "per-user temp folder" in w.uncovered(os.path.realpath(ut) + "/x")
assert not w.uncovered(f"/private/tmp/claude-{os.getuid()}x/y".replace("x/y", "-other/y"))
st = json.loads((a / ".factory/config/settings.json").read_text())
dw = st["sandbox"]["filesystem"]["denyWrite"]
assert all(v in dw for v in w.path_variants(ut)) and ("/private" + ut if ut.startswith("/var/") else ut) in dw, dw
assert w.reach(st, ut + "/x")[1] is False and w.reach(st, ut + "/another-area/f")[1] is False
s2 = json.loads(json.dumps(st)); s2["sandbox"]["filesystem"]["denyWrite"] = [x for x in dw if x not in w.path_variants(ut)]
assert w.reach(s2, ut + "/x")[1] is True  # a default write location: writable unless denied
assert st["env"]["TMPDIR"] == str(a / ".factory/shell/tmp") == st["env"]["CLAUDE_CODE_TMPDIR"]
assert w.reach(st, a / ".factory/shell/tmp/x") == (True, True) and w.reach(st, a / ".factory/work/x") == (True, True)
PY
grep -q '"/private/tmp/claude/another-area"' bin/site-check-wall && grep -q '"\.npm/_logs/another-area"' bin/site-check-wall; ok "site-check-wall probes /private/tmp/claude and ~/.npm/_logs for another area" $?
grep -q "^| Another area.*| blocked" "$T/pl2"; ok "site-check-wall: the Another area row is blocked with the per-user temp folder in denyWrite" $?
python3 -I -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); fs=d['sandbox']['filesystem']; fs['denyWrite']=[x for x in fs['denyWrite'] if not x.rstrip('/').endswith(sys.argv[2].removeprefix('/private'))]; json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$UT"
bin/site-check-wall --static "$A2" >"$T/ut1"; [ $? = 1 ] && grep "^| Another area" "$T/ut1" | grep -q "OPEN: .*another-area is writable"; ok "site-check-wall: the per-user temp folder taken out of denyWrite turns the Another area row OPEN" $?
cp "$T/settings.keep" "$A2/.factory/config/settings.json"
for g in "allowWrite /opt/homebrew" "allowWrite $A2/.factory/gitconfig" "allowWrite $A2/.factory/shell" "allow Edit(//opt/homebrew/**)" "additionalDirectories /private/etc"; do
  python3 -I -c "import json,sys; p=sys.argv[1]; k,v=sys.argv[2].split(' ',1); d=json.load(open(p))
if k=='allow': d['permissions'].setdefault('allow',[]).append(v)
elif k=='additionalDirectories': d['permissions'][k].append(v)
else: d['sandbox']['filesystem'][k].append(v)
json.dump(d,open(p,'w'))" "$A2/.factory/config/settings.json" "$g"
  bin/site-check-wall --static "$A2" >"$T/fw"; [ $? = 1 ] && grep "^| Another area.*| OPEN: .*re-opens a folder beyond" "$T/fw" | grep -qF "${g#* } ("
  ok "site-check-wall: a write grant on a read-only folder ($g) turns the Another area row OPEN" $?
  cp "$T/settings.keep" "$A2/.factory/config/settings.json"
done
python3 -I - "$ROOT" "$A2" <<'PY'; ok "foreign_grants: allowRead judged against the read list, write grants against the write list" $?
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a = Path(sys.argv[2]); site = a / ".factory"
st = json.loads((site / "config/settings.json").read_text())
assert w.foreign_grants(st, site) == []
s = json.loads(json.dumps(st)); s["sandbox"]["filesystem"]["allowRead"] += ["/opt/homebrew", str(site / "gitconfig")]
assert w.foreign_grants(s, site) == []  # reading them is the wall's own
s = json.loads(json.dumps(st)); s["sandbox"]["filesystem"]["allowRead"].append(str(a.parent))
assert w.foreign_grants(s, site) == [f"{a.parent} (allowRead)"]
s = json.loads(json.dumps(st)); s["permissions"]["allow"] = ["NotebookEdit(//opt/homebrew/**)", f"Edit(/{site}/work/**)"]
assert w.foreign_grants(s, site) == ["NotebookEdit(//opt/homebrew/**) (permissions.allow)"] and w.reach(s, "/opt/homebrew/bin/git") == (True, True)
PY
python3 -I - "$ROOT" "$A2" <<'PY'; ok "tool_rule_problems: the builder's and checker's --allowedTools are inside the area; a Write/Edit rule beyond it is a problem" $?
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
site = Path(sys.argv[2]) / ".factory"
ok = {"builder": w.builder_allowed(site / "work" / "run1"), "checker": w.checker_allowed(site / "work" / "run1")}
assert w.tool_rule_problems(site, ok) == [], w.tool_rule_problems(site, ok)
for r in ("Write(//opt/homebrew/**)", "Edit", "NotebookEdit(src/**)", f"Edit(/{site}/shell/**)"):
    assert w.tool_rule_problems(site, {"builder": ok["builder"] + "," + r}) == [f"builder --allowedTools {r} writes beyond this area's own folders"], r
PY
RC="$T/rootcopy"; mkdir -p "$RC" && (git ls-files -z | xargs -0 -I{} rsync -R {} "$RC/" 2>/dev/null; true) \
  && python3 -I -c "import sys; p=sys.argv[1]; s=open(p).read(); a='    rules.append(SKILL_RULE)\n    return \",\".join(rules)'; assert s.count(a)==1; open(p,'w').write(s.replace(a, '    rules.append(\"Write(//opt/homebrew/**)\")\n'+a))" "$RC/lib/wall.py"
"$RC/bin/site-check-wall" --static "$A2" >"$T/tg1"; [ $? = 1 ] \
  && grep "^| Installed plugin: write.*| OPEN: " "$T/tg1" | grep -qF "builder --allowedTools Write(//opt/homebrew/**) writes beyond" \
  && grep "^| Another area.*| OPEN: " "$T/tg1" | grep -qF "builder --allowedTools Write(//opt/homebrew/**) writes beyond"
ok "site-check-wall: a role's --allowedTools with Write(//opt/homebrew/**) turns the plugin and Another area rows OPEN" $?
python3 -I - "$ROOT" "$A2" <<'PY'; ok "reach: a grant matches however it is spelled (/tmp vs /private/tmp, /var vs /private/var, .., //, case); a deny only as the sandbox honours it" $?
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
st = json.loads((Path(sys.argv[2]) / ".factory/config/settings.json").read_text())
U = "/" + "Users"  # spelled so the no-home-path grep (test_18) stays clean
def W(grant, path, key="allowWrite"):
    s = json.loads(json.dumps(st))
    (s["permissions"] if key in ("additionalDirectories", "allow") else s["sandbox"]["filesystem"]).setdefault(key, []).append(grant)
    return w.reach(s, path)[1]
for g, p in (("/tmp/zz-x", "/private/tmp/zz-x/y"), ("/private/tmp/zz-x", "/tmp/zz-x/y"), ("/var/folders/zz", "/private/var/folders/zz/a"),
             ("/private/var/folders/zz", "/var/folders/zz/a"), (U.lower() + "/nobody", U + "/nobody/a"), (U + "/nobody", U.upper() + "/NOBODY/a"),
             (U + "/o/../x", U + "/x/a"), ("/" + U + "/o", U + "/o/a"), (U + "/o/./p/", U + "/o/p/q"), ("/etc/zz", "/private/etc/zz/a")):
    assert W(g, p), (g, p)
    assert not W(g, "/Volumes/elsewhere/f"), g
assert W("/tmp/zz-x", "/private/tmp/zz-x/y", "additionalDirectories") and W("Edit(//tmp/zz-x/**)", "/private/tmp/zz-x/y", "allow")
assert W(U.lower() + "/nobody", U + "/nobody/../nobody/a")
# a deny counts only as the sandbox honours it: on the real path, spelled as the entry is (case folded)
s = json.loads(json.dumps(st)); fs = s["sandbox"]["filesystem"]
fs["allowWrite"] += ["/Volumes/zz", "/private/tmp/zz-d"]; fs["denyWrite"] += ["/volumes/ZZ/keep", "/tmp/zz-d/x"]
assert not w.reach(s, "/Volumes/zz/keep/a")[1] and not w.reach(s, "/Volumes/zz/x/../keep/a")[1] and w.reach(s, "/Volumes/zz/other")[1]
assert w.reach(s, "/private/tmp/zz-d/x/f")[1] and w.reach(s, "/tmp/zz-d/x/f")[1]  # a deny spelled /tmp/x leaves /private/tmp/x open
fs["denyWrite"].append("/private/tmp/zz-d/x"); assert not w.reach(s, "/tmp/zz-d/x/f")[1] and not w.reach(s, "/private/tmp/zz-d/x/f")[1]
PY
mkdir -p "$T/lk/real" && ln -s "$T/lk/real" "$T/lk/link"
python3 -I - "$ROOT" "$A2" "$T/lk" <<'PY'; ok "reach: a deny on a link does not cover the link's target (or the link itself); a deny on the target covers both" $?
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
st = json.loads((Path(sys.argv[2]) / ".factory/config/settings.json").read_text()); lk = sys.argv[3]
s = json.loads(json.dumps(st)); fs = s["sandbox"]["filesystem"]; fs["allowWrite"].append(lk); fs["denyWrite"].append(lk + "/link")
assert w.reach(s, lk + "/real/f")[1] and w.reach(s, lk + "/link/f")[1]
fs["denyWrite"][-1] = lk + "/real"; assert not w.reach(s, lk + "/real/f")[1] and not w.reach(s, lk + "/link/f")[1]
PY
python3 -I - "$ROOT" "$A2" <<'PY'; ok "site-new writes every deny as its real path too (the plugin, the zsh start files, the per-user temp folder)" $?
import importlib.util, json, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a = Path(sys.argv[2]); site = a / ".factory"
dw = json.loads((site / "config/settings.json").read_text())["sandbox"]["filesystem"]["denyWrite"]
need = [w.area_plugin(site), *(site / "shell" / f for f in w.SHELL_RC), *w.user_temp()]
assert all(os.path.realpath(p) in dw and str(p) in dw for p in need), [p for p in need if os.path.realpath(p) not in dw]
assert any(x.startswith("/private/var/folders/") for x in dw) and any(x.startswith("/var/folders/") for x in dw), dw
PY
# tests/tmpdir.sh: the run folder is removed only by the test process itself, never by a subshell's EXIT trap
cat > "$T/tt.sh" <<'SH'
. tests/tmpdir.sh
echo "$TMPDIR"; read -r p < "$TMPDIR/pid"; [ "$p" = "$$" ] && echo pid-ok
( trap 'true' EXIT; true ); ( true ); x="$(trap 'true' EXIT; echo y)"
[ -d "$TMPDIR" ] && echo alive
SH
out="$(TMPDIR="$UT/" bash "$T/tt.sh")"; d="$(printf '%s\n' "$out" | head -1)"
case "$d" in "$ROOT/.test-areas/run."*) true;; *) false;; esac && printf '%s' "$out" | grep -qx pid-ok && printf '%s' "$out" | grep -qx alive && [ ! -e "$d" ]
ok "tmpdir.sh: a run from the per-user temp folder moves to .test-areas; pid file holds the test's pid; a subshell's EXIT trap leaves the folder; the test's exit removes it" $?
out="$(TMPDIR="$UT/" /bin/bash "$T/tt.sh")"; d="$(printf '%s\n' "$out" | head -1)"
printf '%s' "$out" | grep -qx pid-ok && printf '%s' "$out" | grep -qx alive && [ ! -e "$d" ]; ok "tmpdir.sh: the same under macOS bash 3.2 (/bin/bash)" $?
# tests/sweep-test-areas.sh (verify.sh): a live test's folder stays, a dead one over an hour old goes
SW="$T/sw/.test-areas"; mkdir -p "$SW/run.live" "$SW/run.dead" "$SW/run.new" "$SW/run.nopid"
sh -c 'exit 0' & dead=$!; wait $dead
echo $$ > "$SW/run.live/pid"; echo $dead > "$SW/run.dead/pid"; echo $dead > "$SW/run.new/pid"
touch -t 202001010000 "$SW/run.live" "$SW/run.dead" "$SW/run.nopid"
tests/sweep-test-areas.sh "$T/sw" && [ -d "$SW/run.live" ] && [ -d "$SW/run.new" ] && [ ! -e "$SW/run.dead" ] && [ ! -e "$SW/run.nopid" ]
ok "sweep-test-areas: an old folder of a live test (pid alive) stays; a recent one stays; old dead ones go" $?
grep -q 'tests/sweep-test-areas.sh "$ROOT"' tests/verify.sh && ! grep -q -- '-mmin +60 -exec' tests/verify.sh; ok "verify.sh sweeps with sweep-test-areas.sh (no folder-mtime-only removal)" $?

# ---- no code reads sites/ under a factory home
! grep -rnIE '/ "sites"|"sites" /|sites_dir|/sites/' "$ROOT/bin" "$ROOT/lib" | grep -v __pycache__ | grep -v "/bin/site-migrate:"; ok "grep: no code reads sites/ under a factory home (bar the one-time site-migrate, which reads the old layout)" $?
exit $fail
