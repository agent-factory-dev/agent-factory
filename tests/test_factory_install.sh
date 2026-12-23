#!/usr/bin/env bash
# factory-install copies the commit, never the working tree, into a temp home. The skills and the session starter run from that copy.
set -u
cd "$(dirname "$0")/.."
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
T="$H/repo"; mkdir "$T"
cp -R .claude-plugin agents skills bin core lib bot templates control delivery github ideas reports setup "$T"/
export AGENT_FACTORY_HOME="$H/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t PYTHONDONTWRITEBYTECODE=1
find "$T" -name __pycache__ -prune -exec rm -rf {} +
git -C "$T" init -q -b main && git -C "$T" add -A && git -C "$T" commit -qm base; ok "temp repo" $?
CUR="$H/home/plugin/current"
"$T/bin/factory-install" >"$H/out" 2>&1; ok "clean tree installs" $?
[ "$(readlink "$CUR")" = "$(sed -n 's/^current -> //p' "$H/out")" ] && [ -f "$H/home/plugin/$(readlink "$CUR").lock" ]; ok "current points at it, with a lock beside it" $?
( cd / && "$CUR/bin/factory-project" list ) >/dev/null 2>&1; ok "the installed factory-project runs" $?
( cd / && "$CUR/bin/factory-project" --help 2>&1 | grep -q "factory-project start" ); ok "...and offers the session starter" $?
for c in factory factory-bot factory-dashboard factory-login; do ( cd / && "$CUR/bin/$c" --help ) >"$H/help" 2>&1 && grep -q "usage" "$H/help"; ok "the installed $c runs" $?; done
[ -f "$CUR/skills/braindump/SKILL.md" ] && [ -f "$CUR/skills/rethink/SKILL.md" ] && [ -f "$CUR/agents/roles/builder.md" ]; ok "the skills and agents are in it" $?
python3 -I - "$CUR" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1]); m = json.loads((root / ".claude-plugin/plugin.json").read_text())
sys.exit(any(not (root / p).exists() for p in m["agents"] + m["skills"]))
PY
ok "every agent and skill the manifest names is in it" $?
echo "# changed" >> "$T/skills/rethink/SKILL.md"
"$T/bin/factory-install" >"$H/out" 2>&1; [ $? = 1 ] && grep -q "uncommitted" "$H/out"; ok "an edited file under skills/: refused, and it says why" $?
echo x > "$T/skills/untracked.txt"
"$T/bin/factory-install" --dirty >/dev/null 2>&1; ok "--dirty installs" $?
[ ! -e "$CUR/skills/untracked.txt" ] && ! grep -q "# changed" "$CUR/skills/rethink/SKILL.md"; ok "...the commit, without the edit and the untracked file" $?
case "$(readlink "$CUR")" in *-dirty) ok "...and is named -dirty" 0;; *) ok "...and is named -dirty" 1;; esac
rm "$T/skills/untracked.txt"; ln -s /etc/hosts "$T/skills/link"; git -C "$T" add -A; git -C "$T" commit -qm link
"$T/bin/factory-install" >/dev/null 2>&1; [ $? = 1 ]; ok "a committed symlink is refused" $?
"$T/bin/factory-install" --area /x >/dev/null 2>&1; [ $? = 2 ]; ok "an unknown option: exit 2" $?
mkdir -p "$H/user/.local/bin"; git -C "$T" rm -q skills/link; git -C "$T" commit -qm "no link"
ln -s "$H/user/.agent-factory/plugin/current/bin/gone" "$H/user/.local/bin/gone"; ln -s /nowhere "$H/user/.local/bin/other"
env -u AGENT_FACTORY_HOME HOME="$H/user" PATH="$H/user/.local/bin:$PATH" "$T/bin/factory-install" >"$H/out" 2>&1; ok "installs into a home of its own" $?
"$H/user/.local/bin/factory-dashboard" --help >/dev/null 2>&1; ok "...the owner's commands are linked" $?
grep "^note: " "$H/out" | grep -q "/gone" && ! grep -q "/other" "$H/out" && [ -L "$H/user/.local/bin/gone" ]; ok "...an old link of its own that leads nowhere is named, and left" $?
exit $fail
