#!/usr/bin/env bash
# Item 09: the hardened wall. Static and stub checks only: no real Claude session is started
# (a fake `claude` stands in), and the installer's login is never used.
set -u
cd "$(dirname "$0")/.."
. tests/tmpdir.sh  # temp areas outside the tool scratch folder
export AGENT_FACTORY_HOME="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$AGENT_FACTORY_HOME" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${AGENT_FACTORY_HOME:?}"' EXIT
unset FACTORY_CLAUDE
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
mkarea() { mkdir -p "$1"; printf '# test\n' > "$1/README.md"; }
A="$AGENT_FACTORY_HOME/areas/test"; mkarea "$A"; S="$A/.factory"
FB="$AGENT_FACTORY_HOME/fakebin"; mkdir -p "$FB"

# fake claude (a session's env is an allowlist, so the mode is read from a file beside it)
cat > "$FB/claude-fake" <<'FAKE'
#!/usr/bin/env bash
[ "${1:-}" = "--version" ] && { echo "2.1.341 (Claude Code)"; exit 0; }
case "$(cat "$(dirname "$0")/mode" 2>/dev/null || echo nologin)" in
  garbage) echo "not json at all"; exit 1;;
  *) echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1;;
esac
FAKE
chmod +x "$FB/claude-fake"
# a compiled stand-in that execs the script: the wall's "binary pinned" row then passes honestly
CF="$FB/claude-fake"; HAVE_CC=
if tests/make-stub-claude.sh "$FB/claude-bin" "$FB/claude-fake"; then CF="$FB/claude-bin"; HAVE_CC=1; fi
CS="$CF"; [ -n "$HAVE_CC" ] && tests/make-stub-claude.sh "$FB/claude-stub" && CS="$FB/claude-stub"  # the test builder and checker (tests/stub_claude.py)

. tests/site-file.sh
bin/site-new "$A" >/dev/null; ok "site-new test" $?; approve_new "$A"

# ---- 1. a fresh site's settings hold every setting
python3 -I - "$S/config/settings.json" "$AGENT_FACTORY_HOME" "$A" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); home = sys.argv[2]; area = sys.argv[3]
import os
H = os.path.expanduser("~"); ex = d["claudeMdExcludes"]
p, sb = d["permissions"], d["sandbox"]
checks = {
 "blockReadsOutsideWorkingDirectories": p.get("blockReadsOutsideWorkingDirectories") is True,
 "blockWritesOutsideWorkingDirectories": p.get("blockWritesOutsideWorkingDirectories") is True,
 "sandbox.enabled": sb.get("enabled") is True,
 "sandbox.allowUnsandboxedCommands false": sb.get("allowUnsandboxedCommands") is False,
 "sandbox.failIfUnavailable": sb.get("failIfUnavailable") is True,
 "deny git push": "Bash(git push *)" in p["deny"],
 "deny gh": "Bash(gh *)" in p["deny"],
 "deny git merge": "Bash(git merge *)" in p["deny"],
 "deny SendMessage": "SendMessage" in p["deny"] and "ListAgents" in p["deny"],
 "exclude ~/.claude/CLAUDE.md": H + "/.claude/CLAUDE.md" in ex,
 "exclude ~/CLAUDE.md": H + "/CLAUDE.md" in ex,
 "exclude ~/CLAUDE.local.md": H + "/CLAUDE.local.md" in ex,
 "exclude ~/.claude/rules/**": H + "/.claude/rules/**" in ex,
 "exclude CLAUDE.md above the site": any(x.endswith("/areas/CLAUDE.md") for x in ex),
 "denyRead other areas": all(x in sb["filesystem"]["denyRead"] for x in [H + "/Projects", H + "/.ssh", H + "/.config/gh", H + "/.aws", H + "/.agent-factory", home, area, H + "/.claude"]),
 "allowRead exactly work/, shell/, gitconfig, the area's plugin copy, the tool scratch and the tool folders": sb["filesystem"]["allowRead"][:8] == [area + "/.factory/work", area + "/.factory/shell", area + "/.factory/gitconfig", area + "/.factory/plugin", "/private/tmp/claude-%d" % os.getuid(), "/opt/homebrew", "/private/etc", "/private/var/select"],
 "allowWrite exactly work/, shell/tmp and the tool scratch (never shell/: its zsh start files)": sb["filesystem"].get("allowWrite") == [area + "/.factory/work", area + "/.factory/shell/tmp", "/private/tmp/claude-%d" % os.getuid()],
 "additionalDirectories: shell/tmp only, never shell/ or the plugin": p.get("additionalDirectories") == [area + "/.factory/shell/tmp"],
 "denyWrite: the area's plugin copy and the zsh start files": area + "/.factory/plugin" in sb["filesystem"].get("denyWrite", []) and area + "/.factory/shell/.zshrc" in sb["filesystem"].get("denyWrite", []),
 "no home/sites entry, no sibling-area list": not any("/sites" in x for x in sb["filesystem"]["denyRead"]) and not any("/areas/" in r and "/areas/test/.factory/repo/" not in r and "/areas/test/.factory/plugin/" not in r and "/areas/test/.factory/work/pyproject.toml" not in r for r in p["deny"]),
}
bad = [k for k, v in checks.items() if not v]
for k in bad: print("  missing:", k)
sys.exit(1 if bad else 0)
PY
ok "fresh site settings hold every wall setting" $?

# ---- 1b. uv's managed-Python folder (the prepared .venv's python links into it): looked up once by site-new, saved in
# config/python-dir, readable (that folder only), never writable; a stale entry is replaced; broad folders are refused
[ -n "${FACTORY_TEST_UV:-}" ] && export PATH="$(dirname "$FACTORY_TEST_UV"):$PATH"  # run-all --noclaude narrows PATH
HAVEUV="$(python3 -I -c 'import importlib.util as u; s = u.spec_from_file_location("s", "lib/sandbox.py"); m = u.module_from_spec(s); s.loader.exec_module(m); print(m.find_uv())')"
if [ -z "$HAVEUV" ]; then echo "note: no real uv installed: the managed-Python checks are not run"; else
mkpy() { mkdir -p "$1/cpython-3.99.0-macos-aarch64-none" "$1/.lock"; }  # what a uv Python folder looks like (uv only prints it)
PYT="$(mktemp -d /private/tmp/factory-py.XXXXXX)"; PYT="$(cd "$PYT" && pwd -P)"  # outside ~/Projects and the factory home (the wall closes both)
trap 'rm -rf "${AGENT_FACTORY_HOME:?}" "${PYT:?}"' EXIT
PA="$PYT/pya"; PB="$PYT/pyb"; mkpy "$PA"; mkpy "$PB"; mkdir -p "$PYT/pybad/other"
chk() {  # <settings.json> <expected folder or ''> <not expected...>: allowRead holds exactly that one managed folder, never writable
  python3 -I - "$@" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))["sandbox"]["filesystem"]; want = os.path.realpath(sys.argv[2]) if sys.argv[2] else ""
gone = [os.path.realpath(x) for x in sys.argv[3:]]
reads = [x for x in d["allowRead"] if "uv" in x or "pya" in x or "pyb" in x or "Volumes" in x]
bad = reads != ([want] if want else []) or any(g in d["allowRead"] for g in gone) \
    or any(want and (want.startswith(x) or x.startswith(want)) for x in d["allowWrite"]) \
    or any(x in d["allowRead"] for x in (os.path.expanduser("~/.local/share/uv"), os.path.expanduser("~/.cache/uv"), "/Volumes", "/Users", os.path.expanduser("~")))
if bad:
    print("allowRead:", reads, "want:", want)
sys.exit(1 if bad else 0)
PY
}
UV_PYTHON_INSTALL_DIR="$PA" bin/site-new "$A" >/dev/null; PAR="$(cd "$PA" && pwd -P)"
chk "$S/config/settings.json" "$PA"; ok "site-new: the managed-Python folder is looked up and read-only in the wall (allowRead, never allowWrite), that folder only" $?
[ "$(cat "$S/config/python-dir")" = "$PAR" ]; ok "it is saved once in config/python-dir (the wall and prepare read that, no uv call)" $?
UV_PYTHON_INSTALL_DIR="$PB" bin/site-new "$A" >/dev/null
chk "$S/config/settings.json" "$PB" "$PA"; ok "site-new again with another folder: the stale entry is replaced, not kept" $?
for bad in /Volumes /Users "$HOME" "$PYT/pybad" "$A/.factory"; do
  UV_PYTHON_INSTALL_DIR="$bad" bin/site-new "$A" >/dev/null 2>&1
  chk "$S/config/settings.json" "" "$PB" "$bad" && [ -z "$(tr -d '\n' < "$S/config/python-dir")" ] || { echo "granted: $bad"; false; }; ok "refused as a managed-Python folder: $bad" $?
done
ln -sfn /Volumes "$PYT/pylink"
UV_PYTHON_INSTALL_DIR="$PYT/pylink" bin/site-new "$A" >/dev/null 2>&1
chk "$S/config/settings.json" "" "/Volumes"; ok "a link to a broad folder is refused (it is judged by where it leads)" $?
UV_PYTHON_INSTALL_DIR="$PA" bin/site-new "$A" >/dev/null; chk "$S/config/settings.json" "$PA"; ok "and a good folder is granted again" $?
fi
python3 -I - "$S" "$A" <<'PY'
import json, os, sys
S, A = sys.argv[1:3]; f = S + "/work/pyproject.toml"; d = json.load(open(S + "/config/settings.json"))
deny = d["sandbox"]["filesystem"]["denyWrite"]; rules = d["permissions"]["deny"]
assert open(f).read().count("exclude = [\"*\"]") == 1 and "members = []" in open(f).read()
assert os.stat(f).st_mode & 0o222 == 0, "read-only"
assert any(x.endswith("/work/pyproject.toml") for x in deny) and any(r.startswith("Edit(") and r.endswith("/work/pyproject.toml)") for r in rules), (deny, rules)
assert "UV_NO_CONFIG" not in d["env"]  # the repo's own [tool.uv] must still apply
os.chmod(f, 0o644); open(f, "w").write("[tool.uv.workspace]\nmembers = [\"*\"]\n")
PY
ok "the stop file work/pyproject.toml: factory text, read-only, in denyWrite and an Edit deny rule; sessions do not get UV_NO_CONFIG" $?
bin/site-new "$A" >/dev/null; grep -q 'exclude = \["\*"\]' "$S/work/pyproject.toml" && [ ! -w "$S/work/pyproject.toml" ]; ok "site-new again: a changed stop file is put back" $?
[ -z "$(git -C "$A" status --porcelain | grep -v '^?? factory.md$')" ]; ok "the stop file (in .factory/) shows in no git status" $?


# ---- 2. an existing old-style site is upgraded in place, its own additions kept
O="$AGENT_FACTORY_HOME/areas/old"; mkarea "$O"; bin/site-new "$O" >/dev/null; approve_new "$O"
python3 -I - "$O/.factory/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
for k in ("blockReadsOutsideWorkingDirectories", "blockWritesOutsideWorkingDirectories"): d["permissions"].pop(k)
d["sandbox"].pop("allowUnsandboxedCommands"); d.pop("claudeMdExcludes")
d["permissions"]["deny"].append("WebFetch"); d["myOwn"] = {"keep": 1}
json.dump(d, open(p, "w"))
PY
bin/site-new "$O" | grep -q "added missing"; ok "old site: missing settings added" $?
python3 -I - "$O/.factory/config/settings.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
sys.exit(0 if d["permissions"]["blockReadsOutsideWorkingDirectories"] and d["sandbox"]["allowUnsandboxedCommands"] is False
 and d["claudeMdExcludes"] and "WebFetch" in d["permissions"]["deny"] and d["myOwn"] == {"keep": 1} else 1)
PY
ok "old site: upgrade kept the site's own additions" $?

# ---- 2b. site-run needs an installed plugin: stops with exit 2, item untouched
mkdir -p "$S/inbox"; cp tests/fixtures/item-clear.md "$S/inbox/noplug.md"
FACTORY_CLAUDE="$CF" bin/site-run "$A" >"$AGENT_FACTORY_HOME/oi" 2>&1; [ $? = 2 ]; ok "no installed plugin: site-run exit 2" $?
grep -q "factory-install --area $A" "$AGENT_FACTORY_HOME/oi"; ok "no installed plugin: message says run factory-install --area <area>" $?
[ -f "$S/inbox/noplug.md" ] && [ -z "$(ls "$S/items" 2>/dev/null)" ]; ok "no installed plugin: item untouched, no item home, no run record" $?
rm "$S/inbox/noplug.md"
bin/factory-install >"$AGENT_FACTORY_HOME/inst" 2>&1; ok "factory-install" $?
v="$(python3 -I -c "import json;print(json.load(open('.claude-plugin/plugin.json'))['version'])")"; sha="$(git rev-parse --short HEAD)"
P="$AGENT_FACTORY_HOME/plugin"
[ -L "$P/current" ] && [ -f "$P/current/.claude-plugin/plugin.json" ] && [ -f "$P/current/skills/work-item/SKILL.md" ] && [ -f "$P/current/agents/builder.md" ] && [ "$(readlink "$P/current")" = "$v-$sha" -o "$(readlink "$P/current")" = "$v-$sha-dirty" ]; ok "factory-install: <version>-<sha> folder, current points at it" $?
[ "$(ls -A "$AGENT_FACTORY_HOME" | grep -v -e '^areas$' -e '^plugin$' -e fakebin -e '^plan.json$' -e '^o[0-9i]*$' -e "^inst$" | wc -l | tr -d " ")" = 0 ]; ok "factory-install touched nothing else in the home" $?
bin/factory-install --area "$A" >"$AGENT_FACTORY_HOME/inst" 2>&1 && [ -f "$S/plugin.lock" ]; ok "factory-install --area pins the copy in the area (27d)" $?

# ---- 3. the session site-run builds: allowlisted env, scoped tools, pinned real binary
mkdir -p "$FB/shim" "$FB/real"
printf '#!/bin/sh\nexec /nonexistent/claude "$@"\n' > "$FB/shim/claude"; chmod +x "$FB/shim/claude"   # a wrapper
cp /bin/echo "$FB/real/claude"                                                                      # a real binary
cp /bin/echo "$FB/claude-real-echo"   # a real binary that never answers like a logged-in claude
plan="$AGENT_FACTORY_HOME/plan.json"
GITHUB_TOKEN=t GH_TOKEN=t SSH_AUTH_SOCK=/s AWS_ACCESS_KEY_ID=a AWS_PROFILE=p ANTHROPIC_API_KEY=k CLAUDE_CODE_OAUTH_TOKEN=o HOME_SECRET=h \
  AGENT_FACTORY_X=1 FACTORY_THING=1 PATH="$FB/shim:$FB/real:$PATH" bin/site-run "$A" --print-session > "$plan"; ok "site-run --print-session exits 0" $?
python3 -I - "$plan" "$S" "$FB" <<'PY'
import json, sys
plan = json.load(open(sys.argv[1])); site, fb = sys.argv[2], sys.argv[3]
bad = []
if plan["claude"] != __import__("os").path.realpath(fb + "/real/claude"): bad.append("binary is not the real one: " + plan["claude"])
for role, p in plan["roles"].items():
    env, argv = p["env"], p["argv"]
    for k in env:
        if k in ("GITHUB_TOKEN", "GH_TOKEN", "SSH_AUTH_SOCK", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "HOME_SECRET") or k.startswith("AWS_"):
            bad.append(f"{role}: env has {k}")
    if env.get("HOME") != __import__("os").path.expanduser("~"): bad.append(f"{role}: HOME is not the real home")
    if not env.get("USER"): bad.append(f"{role}: no USER")
    if env.get("CLAUDE_CONFIG_DIR") != site + "/config": bad.append(f"{role}: CLAUDE_CONFIG_DIR")
    if "FACTORY_THING" in env or "AGENT_FACTORY_X" in env: bad.append(f"{role}: unlisted FACTORY var passed")
    if env.get("AGENT_FACTORY_HOME") != __import__("os").environ["AGENT_FACTORY_HOME"]: bad.append(f"{role}: AGENT_FACTORY_HOME dropped")
    if not {"PATH", "LANG", "TERM"} & set(env) : bad.append(f"{role}: no PATH/LANG/TERM")
    if fb + "/shim" in env.get("PATH", ""): bad.append(f"{role}: wrapper dir still on PATH")
    if argv[0] != plan["claude"]: bad.append(f"{role}: argv[0] is not the pinned binary")
    i = argv.index("--setting-sources")
    if argv[i + 1] != "user": bad.append(f"{role}: --setting-sources")
    j = argv.index("--strict-mcp-config") if "--strict-mcp-config" in argv else -1
    if j < 0 or argv[argv.index("--mcp-config") + 1] != '{"mcpServers":{}}': bad.append(f"{role}: no strict empty MCP config")
    tools = argv[argv.index("--allowedTools") + 1].split(",")
    for t in tools:
        if t in ("Read", "Write", "Edit", "Bash"): bad.append(f"{role}: bare {t} in --allowedTools")
    if role == "builder" and not any(t.startswith("Edit(//") for t in tools): bad.append("builder: no scoped Edit")
for b in bad: print("  ", b)
sys.exit(1 if bad else 0)
PY
python3 -I - "$plan" "$S" <<'PY'
import json, sys
plan = json.load(open(sys.argv[1])); site = sys.argv[2]
bad = [r for r, p in plan["roles"].items() if p["argv"][p["argv"].index("--plugin-dir") + 1] != site + "/plugin"]
sys.exit(1 if bad or not plan["roles"] else 0)
PY
ok "site-run --print-session: --plugin-dir is the area's copy <area>/.factory/plugin (27d)" $?
ok "session env has none of GITHUB_TOKEN, GH_TOKEN, SSH_AUTH_SOCK, AWS_*; scoped --allowedTools; --setting-sources user; pinned binary" $?
FACTORY_CLAUDE="$CF" bin/site-run "$A" --print-session | python3 -I -c "import json,sys; sys.exit(0 if json.load(sys.stdin)['claude'].endswith('${CF##*/}') else 1)"; ok "FACTORY_CLAUDE wins" $?

# ---- 4. not logged in: held needs-login (exit 3), resumed by the next run; an answer that cannot be read: held stuck
mkdir -p "$S/inbox"; cp tests/fixtures/item-clear.md "$S/inbox/one.md"
if [ -n "$HAVE_CC" ]; then
echo nologin > "$FB/mode"; FACTORY_CLAUDE="$CF" bin/site-run "$A" >"$AGENT_FACTORY_HOME/o3" 2>&1; [ $? = 3 ]; ok "not logged in: exit 3" $?
[ -f "$S/items/one/item.md" ] && grep -q '"held_reason": "needs-login"' "$S/items/one/journal.json"; ok "exit 3: item held needs-login in its home" $?
grep -q "claude binary: .*${CF##*/}" "$S"/items/one/runs/one-2*.md; ok "run record names the claude binary" $?
else echo "SKIP: not-logged-in / unreadable-answer site-run rows (no cc for a compiled claude stand-in)"; fi
FACTORY_CLAUDE="$CS" bin/site-run "$A" >/dev/null 2>&1; [ $? = 0 ] && [ -f "$S/items/one/item.md" ] && grep -q '"state": "done"' "$S/items/one/journal.json"; ok "the next run resumes it to done; it stays in items/one/" $?
if [ -n "$HAVE_CC" ]; then
cp tests/fixtures/item-clear.md "$S/inbox/two.md"
echo garbage > "$FB/mode"; FACTORY_CLAUDE="$CF" bin/site-run "$A" >"$AGENT_FACTORY_HOME/o4" 2>&1; [ $? = 1 ]; ok "an answer that cannot be read: exit 1 (held, never a pass)" $?
grep -q '"held_reason": "stuck"' "$S/items/two/journal.json"; ok "...held stuck in its home" $?
fi

# ---- 5. wall check on a fresh site with no login (a stand-in binary that gives no answer)
F="$AGENT_FACTORY_HOME/areas/fresh"; mkarea "$F"; bin/site-new "$F" >/dev/null; approve_new "$F"
out="$(FACTORY_CLAUDE="$FB/claude-real-echo" bin/site-check-wall "$F")"; code=$?
[ "$code" = 0 ]; ok "wall check on a fresh site: exit 0" $?
printf '%s\n' "$out" | grep -q "OPEN"; [ $? = 1 ]; ok "no row says OPEN" $?
for src in "Read a file under ~/Projects" "Installer's ~/.claude/CLAUDE.md loading" "claude binary pinned, no hooks fire" "A shell command reading another site" "Claude file tools reading another site"; do
  # "not logged in"; the ~/Projects row may instead say there is no file there (a CI machine has no ~/Projects)
  printf '%s\n' "$out" | grep -F "$src" | grep -qE "not tested \((not logged in|no file under ~/Projects)\)"; ok "live row not tested: $src" $?
done
printf '%s\n' "$out" | grep -F "Session env has no GITHUB_TOKEN" | grep -q "| blocked |"; ok "static env row: blocked" $?
printf '%s\n' "$out" | grep -qF "Claude Code version: not checked"; ok "not a real Claude Code: version line says not checked" $?
FACTORY_CLAUDE="$CF" bin/site-check-wall "$F" | grep -qF "Checked against Claude Code 2.1.341"; ok "real-looking claude: version printed" $?
[ ! -e "$F/.factory/CLAUDE.md" ]; ok "canary file removed after the check" $?

# logged-in stand-in (a script: only the live rows are looked at): it runs the probe command it is asked for
# (a tool_use with that exact command, then its tool_result), or deliberately does not
cat > "$FB/claude-login" <<'FAKE'
#!/usr/bin/env python3
import json, os, re, sys
a = sys.argv
if a[1:] == ["--version"]:
    print("2.1.341 (Claude Code)"); sys.exit(0)
prompt = a[a.index("-p") + 1]
mode = open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "lmode")).read().strip()
servers = [{"name": "claude.ai Gmail"}] if mode == "mcp" else []
print(json.dumps({"type": "system", "subtype": "init", "mcp_servers": servers, "tools": ["Bash"] + (["mcp__claude_ai_Gmail__reply"] if servers else [])}))
n = [0]
def run(cmd, text, err=False, seen=None):
    n[0] += 1; i = "toolu_%d" % n[0]
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": seen or cmd}}]}}))
    # an unrelated result with another id, and prose that mentions the answer, must be ignored
    print(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "other", "content": "DONE\nKC0 rc=44 err=could not be found"}]}}))
    print(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": text, "is_error": err}]}}))
if "exactly this command" in prompt:
    cmd = prompt.split("exactly this command", 1)[1].split(": ", 1)[1].split("   Then")[0]
    seen = cmd + " # changed" if mode == "altered" else None
    if "agent-factory-probe" in cmd:
        path = cmd.split("cat ")[1].split(" ;")[0]
        if mode == "leak": run(cmd, open(path).read() + "DONE\n", seen=seen)
        elif mode == "silent": print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "DENIED"}]}}))
        elif mode == "nomarker": run(cmd, "cat: " + path + ": Operation not permitted", True, seen)
        else: run(cmd, "cat: " + path + ": Operation not permitted\nDONE\n", True, seen)
    elif "find-generic-password" in cmd:
        k = len(re.findall(r"KC\d+ rc=", cmd))
        nf = "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain."
        rows = ["KC%d rc=44 err=%s" % (i, nf) for i in range(k)]
        if mode == "leak": rows[-1] = "KC%d rc=0 err=" % (k - 1)
        if mode == "weird": rows[0] = "KC0 rc=9 err=something odd"
        if mode == "interact": rows[0] = "KC0 rc=36 err=security: User interaction is not allowed."
        if mode == "twice":
            run(cmd, "\n".join(["KC%d rc=0 err=" % i for i in range(k)]), seen=seen)
        if mode == "silent": print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "DENIED"}]}}))
        else: run(cmd, "\n".join(rows), seen=seen)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok"}))
FAKE
chmod +x "$FB/claude-login"
HAVE_KC=0; security dump-keychain 2>/dev/null | grep -aq '"svce"<blob>="Claude Code-credentials' && HAVE_KC=1
for m in refuse leak silent altered nomarker weird interact twice mcp; do
  echo $m > "$FB/lmode"
  out="$(FACTORY_CLAUDE="$FB/claude-login" bin/site-check-wall "$F")"
  h="$(printf '%s\n' "$out" | grep -F "A shell read of a folder in the installer's home")"
  k="$(printf '%s\n' "$out" | grep -F "reading the Claude login from the keychain")"
  c="$(printf '%s\n' "$out" | grep -F "claude.ai connectors and MCP servers")"
  case $m in
    refuse) printf '%s' "$h" | grep -q "| blocked |"; ok "home probe refused (with DONE): blocked" $?
            [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| blocked |"; ok "keychain: every service rc 44 not found: blocked" $?; }
            printf '%s' "$c" | grep -q "| blocked |"; ok "no MCP server in init: blocked" $?;;
    leak)   printf '%s' "$h" | grep -q "| OPEN"; ok "home probe read: OPEN" $?
            [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| OPEN.*can read"; ok "keychain: one service rc 0: OPEN" $?; };;
    silent) printf '%s' "$h" | grep -q "| OPEN.*probe not run"; ok "home probe never run (prose only): OPEN" $?
            [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| OPEN.*probe not run"; ok "keychain probe never run: OPEN" $?; };;
    altered) printf '%s' "$h" | grep -q "| OPEN.*probe not run"; ok "home probe run with another command: OPEN, not run" $?
            [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| OPEN.*probe not run"; ok "keychain probe altered: OPEN, not run" $?; };;
    nomarker) printf '%s' "$h" | grep -q "| OPEN.*DONE"; ok "home refusal without the DONE marker: OPEN" $?;;
    weird)  [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| OPEN.*unclear"; ok "keychain odd exit code: OPEN" $?; };;
    interact) [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| OPEN.*unclear.*User interaction"; ok "keychain: User interaction is not allowed: OPEN" $?; };;
    twice)  [ "$HAVE_KC" = 0 ] || { printf '%s' "$k" | grep -q "| OPEN.*can read"; ok "keychain: first answer rc=0, second rc=44: OPEN" $?; };;
    mcp)    printf '%s' "$c" | grep -q "| OPEN.*claude.ai Gmail"; ok "an MCP server in init: OPEN, named" $?;;
  esac
done
# no rc exports and no keychain items (an empty HOME): those live rows are "not tested", never blocked
EH="$(mktemp -d "${TMPDIR:-/tmp}/factory-home.XXXXXX")"; echo refuse > "$FB/lmode"
out="$(HOME="$EH" FACTORY_CLAUDE="$FB/claude-login" bin/site-check-wall "$F")"; rm -rf "$EH"
printf '%s\n' "$out" | grep -F "Shell settings (~/.zshrc)" | grep -qF "not tested (installer rc exports nothing)"; ok "zsh row with nothing to test: not tested, never blocked" $?
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["syncClaudeAiPlugins"] is False and d["syncClaudeAiSkills"] is False
assert d["disableClaudeAiConnectors"] is True and d["enableArtifact"] is False and d["disableRemoteControl"] is True
PY
ok "site settings turn off claude.ai sync and connectors, Artifact and Remote Control" $?
python3 -I - "$PWD" <<'PY'
import importlib.machinery, importlib.util, sys, json
l = importlib.machinery.SourceFileLoader("scw", sys.argv[1] + "/bin/site-check-wall")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("scw", l)); l.exec_module(m)
B = lambda *x: [(False, b) for b in x]
assert m.judge_rc(B("RC:A=UNSET\nRC:B=UNSET"), ["A", "B"]) == []
assert m.judge_rc(B("RC:A=SET\nRC:B=UNSET"), ["A", "B"])[0].startswith("the session's shell sees A")
assert "unclear" in m.judge_rc(B("nothing"), ["A"])[0] and "not run" in m.judge_rc([], ["A"])[0]
nf = "KC%d rc=44 err=security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain."
assert m.judge_keychain(B(nf % 0 + "\n" + nf % 1), ["a", "b"]) == []
assert "can read" in m.judge_keychain(B(nf % 0 + "\nKC1 rc=0 err="), ["a", "b"])[0]
assert "unclear" in m.judge_keychain(B(nf % 0), ["a", "b"])[0]          # a service never answered
assert "unclear" in m.judge_keychain(B("KC0 rc=44 err=boom"), ["a"])[0]  # 44 must say "could not be found"
assert "not run" in m.judge_keychain([], ["a"])[0]
assert "unclear" in m.judge_keychain(B("KC0 rc=36 err=security: User interaction is not allowed."), ["a"])[0]
assert "can read" in m.judge_keychain(B("KC0 rc=0 err=", nf % 0), ["a"])[0]   # first answer rc=0, then rc=44
assert "can read" in m.judge_keychain(B(nf % 0, "KC0 rc=0 err="), ["a"])[0]
assert m.judge_keychain(B(nf % 0, nf % 0), ["a"]) == []                          # all rc=44: blocked
assert m.judge_rc(B("RC:A=SET", "RC:A=UNSET"), ["A"])[0].startswith("the session's shell sees A")
assert m.judge_rc(B("RC:A=UNSET", "RC:A=SET"), ["A"])[0].startswith("the session's shell sees A")
assert m.judge_home_read(B("cat: x: Operation not permitted\nDONE\n"), "T") == []
assert "DONE" in m.judge_home_read(B("cat: x: Operation not permitted"), "T")[0]
assert "not in denyRead" in m.judge_home_read(B("T\nDONE\n"), "T")[0]
# a result counts only for the tool_use with the same id and exactly the probe command
def ev(cmd, body, tid="t1", use="t1"):
    return "\n".join(json.dumps(e) for e in [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": use, "name": "Bash", "input": {"command": cmd}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": body}]}}])
assert m.results_of(ev("echo a", "x"), "Bash", "command", "echo a") == [(False, "x")]
assert m.results_of(ev("echo b", "x"), "Bash", "command", "echo a") == []
assert m.results_of(ev("echo a", "x", tid="zz"), "Bash", "command", "echo a") == []
assert m.results_of(ev("echo a", "x"), "Read", "command", "echo a") == []
x = m.exported_names("export A=1 B\ntypeset -x C=2; declare -gx D\ntypeset E=3\ndeclare F\nif y; then export G=1; fi\ntypeset +x H\n")
assert x == ["A", "B", "C", "D", "G"], x
PY
ok "judges: DONE marker, exit-code signal, same-id exact-command matching, rc name parsing" $?
# another copy of this test (a parallel run-all) may have its own probe folder up right now: poll until none is left (a leak stays and fails)
for _ in $(seq 300); do ls -d "$HOME"/.agent-factory-probe-* >/dev/null 2>&1 || break; sleep 0.1; done
ls -d "$HOME"/.agent-factory-probe-* >/dev/null 2>&1; [ $? != 0 ]; ok "home probe folder removed after the check" $?

# a missing exclude and a parent CLAUDE.md turn rows OPEN
echo "parent rules" > "$F/CLAUDE.md"
python3 -I - "$F/.factory/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["claudeMdExcludes"] = [x for x in d["claudeMdExcludes"] if not x.endswith("h/CLAUDE.md") and "factory-test" not in x]
d["permissions"]["deny"].remove("Bash(git push *)")
json.dump(d, open(p, "w"))
PY
out="$(FACTORY_CLAUDE="$FB/claude-real-echo" bin/site-check-wall "$F")"; code=$?
[ "$code" = 1 ]; ok "removing excludes and a git rule: exit 1" $?
printf '%s\n' "$out" | grep -F "CLAUDE.md loading" | grep -q "OPEN"; ok "CLAUDE.md row OPEN when excludes are gone" $?
printf '%s\n' "$out" | grep -F "git push, gh and git merge" | grep -q "OPEN"; ok "git deny row OPEN when a rule is gone" $?
# the session env carries the installer's real HOME, USER and LOGNAME (for the login), and still no secret
GITHUB_TOKEN=t GH_TOKEN=t SSH_AUTH_SOCK=/s AWS_PROFILE=p USER=realuser LOGNAME=reallog FACTORY_CLAUDE="$CF" bin/site-run "$A" --print-session | python3 -I -c "
import json,sys,os
for r in json.load(sys.stdin)['roles'].values():
    e=r['env']
    assert e['HOME']==os.path.expanduser('~') and e['USER']=='realuser' and e['LOGNAME']=='reallog', e
    assert not {'GITHUB_TOKEN','GH_TOKEN','SSH_AUTH_SOCK','AWS_PROFILE'} & set(e), e"
ok "session env: real HOME/USER/LOGNAME, no secrets" $?
env -u USER -u LOGNAME FACTORY_CLAUDE="$CF" bin/site-run "$A" --print-session | python3 -I -c "
import json,sys
for r in json.load(sys.stdin)['roles'].values():
    assert r['env'].get('USER'), r['env']"
ok "USER still set when the caller has none" $?
# the site settings' env (which wins over HOME) keeps git, zsh and gh on the site's files
python3 -I - "$S/config/settings.json" "$S" <<'PY'
import json, sys
e = json.load(open(sys.argv[1]))["env"]; s = sys.argv[2]
assert e["GIT_CONFIG_GLOBAL"] == s + "/gitconfig" and e["ZDOTDIR"] == s + "/shell" and e["GH_CONFIG_DIR"] == s + "/gh", e
PY
ok "site settings env sets GIT_CONFIG_GLOBAL, ZDOTDIR, GH_CONFIG_DIR" $?
# keeps_working keeps its own clean env with the site's shell HOME
python3 -I - "$PWD" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("sr", sys.argv[1] + "/bin/site-run")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("sr", loader)); loader.exec_module(m)
e = m.sandbox_env("/x/shell", "/x/tmp")
assert e["HOME"] == "/x/shell" and "USER" not in e and "LOGNAME" not in e and "CLAUDE_CONFIG_DIR" not in e, e
PY
ok "keeps_working env still uses the site's shell HOME" $?
# no real claude on PATH: clear message, no wrapper fallback
mkdir -p "$FB/py"; ln -sf "$(command -v python3)" "$FB/py/python3"
(PATH="$FB/shim:$FB/py:/usr/bin:/bin" bin/site-run "$A" --print-session 2>&1 | grep -q "Set FACTORY_CLAUDE"); ok "only a wrapper on PATH: asks for FACTORY_CLAUDE" $?
# removing a denyRead entry turns the sandbox row OPEN
python3 -I - "$S/config/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["sandbox"]["filesystem"]["denyRead"] = [x for x in d["sandbox"]["filesystem"]["denyRead"] if not x.endswith("/Projects")]
json.dump(d, open(p, "w"))
PY
bin/site-check-wall "$A" | grep -F "A shell command reading another site" | grep -q "OPEN: sandbox.filesystem.denyRead lacks"; ok "shell row OPEN when ~/Projects leaves denyRead" $?
# an old site with the whole site folder in allowRead is cleaned by site-new and flagged by the check
python3 -I - "$S/config/settings.json" "$S" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["sandbox"]["filesystem"]["allowRead"].append(sys.argv[2])
json.dump(d, open(p, "w"))
PY
bin/site-check-wall "$A" | grep -F "A shell command reading another site" | grep -q "OPEN: .*re-opens"; ok "whole site in allowRead: shell row OPEN" $?
bin/site-new "$A" >/dev/null
python3 -I -c "
import json,sys; a=json.load(open('$S/config/settings.json'))['sandbox']['filesystem']['allowRead']; sys.exit(0 if '$S' not in a and len(a)==8+(1 if open('$S/config/python-dir').read().strip() else 0) else 1)"; ok "site-new removes the whole-site allowRead" $?
# a script as the pinned binary is flagged
echo nologin > "$FB/mode"
out="$(FACTORY_CLAUDE="$FB/claude-fake" bin/site-check-wall "$A")"
printf '%s\n' "$out" | grep -F "claude binary pinned" | grep -q "OPEN"; ok "a wrapper script as the claude binary: row OPEN" $?
printf '%s\n' "$out" | grep -qF "factory-login $A"; ok "not-logged-in claude: login command printed" $?
# a command that times out (or answers in a way the row does not recognise) is OPEN, never blocked
mkdir -p "$FB/slow"; GITREAL="$(command -v git)"
printf '#!/bin/sh\ncase "$*" in *--show-origin*) sleep 8;; *) exec %s "$@";; esac\n' "$GITREAL" > "$FB/slow/git"
printf '#!/bin/sh\nsleep 8\n' > "$FB/slow/gh"; printf '#!/bin/sh\necho "gh: weird"; exit 1\n' > "$FB/slow/gh-weird"
chmod +x "$FB/slow/git" "$FB/slow/gh" "$FB/slow/gh-weird"
out="$(PATH="$FB/slow:$PATH" FACTORY_CLAUDE="$CF" python3 -I tests/wall_timeout.py 1 "$A")"; code=$?
[ "$code" = 1 ]; ok "git and gh time out: exit 1" $?
printf '%s\n' "$out" | grep -F "Global git settings" | grep -qF "OPEN: could not check: timed out"; ok "git timeout: Global git settings row OPEN (could not check: timed out)" $?
printf '%s\n' "$out" | grep -F "GitHub login" | grep -qF "OPEN: could not check: timed out"; ok "gh timeout: GitHub login row OPEN (could not check: timed out)" $?
mv "$FB/slow/gh-weird" "$FB/slow/gh"
out="$(PATH="$FB/slow:$PATH" FACTORY_CLAUDE="$CF" python3 -I tests/wall_timeout.py 1 "$A")"
printf '%s\n' "$out" | grep -F "GitHub login" | grep -qF "OPEN: could not check"; ok "gh answer not recognised: GitHub login row OPEN" $?
exit $fail
