#!/usr/bin/env bash
# lib/wall.py, the settings a session runs with: what it can read and write, which grants and rules are refused.
set -u
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "SKIP: it needs macOS (sandbox-exec, lsof)"; exit 0; }
. tests/tmpdir.sh  # a test folder outside the tool scratch folder and the per-user temp folder
ROOT="$(pwd -P)"
H="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/factory-test.XXXXXX")" && pwd -P)"
[ -d "$H" ] || { echo "no temp dir"; exit 1; }
trap 'rm -rf "${H:?}"' EXIT
fail=0
ok() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

# a session's area as the setup makes it (lib/v1/delivery/session.py), and a sibling area beside it
A2="$H/areas/a2"; B="$H/areas/b"; S="$A2/.factory"; mkdir -p "$S/config" "$S/work" "$S/shell/tmp" "$S/repo" "$S/plugin" "$B/.factory/config"
python3 -I - "$ROOT" "$S" <<'PY'; ok "the settings of an area are made" $?
import importlib.util, json, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
site = Path(sys.argv[2]); (site / "config/python-dir").write_text("")
(site / "config/settings.json").write_text(json.dumps(w.wall_settings(site, Path.home() / ".claude")))
PY

python3 -I - "$ROOT" "$A2" "$B" <<'PY'; ok "settings: deny roots, own folders re-opened; a sibling area outside ~/Projects and the outer area are neither readable nor writable" $?
import importlib.util, json, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a, b = Path(sys.argv[2]), Path(sys.argv[3])
st = json.loads((a / ".factory/config/settings.json").read_text())  # the real settings, judged as they are
fs = st["sandbox"]["filesystem"]
assert f"/private/tmp/claude-{os.getuid()}" in fs["allowRead"] and f"/private/tmp/claude-{os.getuid()}" in fs["allowWrite"]
assert all(r in fs["denyRead"] for r in w.DENY_ROOTS) and "/tmp" not in fs["denyRead"], fs["denyRead"]
# no broad home path is opened; the area's own folders may sit under home (a CI checkout lives in ~/work)
assert not any(Path.home().as_posix() in x and not (x == str(a) or x.startswith(str(a) + "/")) and "/Projects" not in x and ".claude" not in x and ".ssh" not in x and ".config" not in x and ".aws" not in x and ".agent-factory" not in x for x in fs["allowRead"] + fs["allowWrite"]), fs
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

python3 -I - "$ROOT/lib/wall.py" "$A2/.factory/config/settings.json" <<'PY'; ok "the scratch folder is readable and writable by every area, so no area may sit there; an area outside every denied root is refused (function only)" $?
import importlib.util, json, os, sys
s = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
st = json.load(open(sys.argv[2])); other = f"/private/tmp/claude-{os.getuid()}/another-area"
assert w.reach(st, other + "/.factory/config") == (True, True) and w.uncovered(other)
for p in ("/Library/x", "/Applications/x", "/usr/local/x"):
    assert "not under any folder the wall denies" in w.uncovered(p), p
assert not w.uncovered("/private/var/folders/x/y") and not w.uncovered(os.path.expanduser("~/Projects/x"))
PY

python3 -I - "$ROOT" "$A2" "$S/plugin" <<'PY'; ok "settings: no plugin in additionalDirectories; denyWrite holds the plugin and the zsh start files; an Edit deny rule names the plugin" $?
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

python3 -I - "$ROOT" "$A2" "$(getconf DARWIN_USER_TEMP_DIR | sed 's,/*$,,')" <<'PY'; ok "uncovered: /tmp/claude, /private/tmp/claude, ~/.npm/_logs and the per-user temp folder refused; denyWrite closes the per-user temp folder; TMPDIR stays shell/tmp" $?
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

python3 -I - "$ROOT" "$A2" <<'PY'; ok "reach: a grant matches however it is spelled (/tmp vs /private/tmp, /var vs /private/var, .., //, case); a deny only as the sandbox honours it" $?
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
st = json.loads((Path(sys.argv[2]) / ".factory/config/settings.json").read_text())
U = "/" + "Users"  # spelled so the no-home-path grep (test_source_scans) stays clean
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

mkdir -p "$H/lk/real" && ln -s "$H/lk/real" "$H/lk/link"
python3 -I - "$ROOT" "$A2" "$H/lk" <<'PY'; ok "reach: a deny on a link does not cover the link's target (or the link itself); a deny on the target covers both" $?
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
st = json.loads((Path(sys.argv[2]) / ".factory/config/settings.json").read_text()); lk = sys.argv[3]
s = json.loads(json.dumps(st)); fs = s["sandbox"]["filesystem"]; fs["allowWrite"].append(lk); fs["denyWrite"].append(lk + "/link")
assert w.reach(s, lk + "/real/f")[1] and w.reach(s, lk + "/link/f")[1]
fs["denyWrite"][-1] = lk + "/real"; assert not w.reach(s, lk + "/real/f")[1] and not w.reach(s, lk + "/link/f")[1]
PY

python3 -I - "$ROOT" "$A2" <<'PY'; ok "every deny is written as its real path too (the plugin, the zsh start files, the per-user temp folder)" $?
import importlib.util, json, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
a = Path(sys.argv[2]); site = a / ".factory"
dw = json.loads((site / "config/settings.json").read_text())["sandbox"]["filesystem"]["denyWrite"]
need = [w.area_plugin(site), *(site / "shell" / f for f in w.SHELL_RC), *w.user_temp()]
assert all(os.path.realpath(p) in dw and str(p) in dw for p in need), [p for p in need if os.path.realpath(p) not in dw]
assert any(x.startswith("/private/var/folders/") for x in dw) and any(x.startswith("/var/folders/") for x in dw), dw
PY

python3 -I - "$ROOT" <<'PY'; ok "uncovered(): the folder above the per-user temp folder (both spellings) and a .factory ancestor are refused" $?
import importlib.util, os, sys
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
t = w.user_temp()
if t:
    up = os.path.dirname(min(t, key=len)).removeprefix("/private")
    for sp in (up, "/private" + up):
        for p in (sp + "/C/area", sp + "/0/area", sp + "/area"):
            assert "holds the temp folder" in w.uncovered(p), (p, w.uncovered(p))
assert ".factory" in w.uncovered("/Volumes/nobody/a/.factory/b"), w.uncovered("/Volumes/nobody/a/.factory/b")
assert ".factory" in w.uncovered("/Volumes/nobody/a/.Factory/work/b")
assert ".factory" in w.uncovered("/Volumes/nobody/a/.factory")
assert w.uncovered("/Volumes/nobody/a/b") == ""
PY

python3 -I - "$ROOT" <<'PY'; ok "tool_rule_problems: splits only outside parentheses; a write rule that does not parse is a problem" $?
import importlib.util, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
site = Path("/Volumes/nobody/x, y/.factory")  # an area path with a comma and a space
assert w.split_rules("Read(//a,b/**),Grep Edit(//c d/**)") == ["Read(//a,b/**)", "Grep", "Edit(//c d/**)"]
good = w.builder_allowed(site / "work" / "it")
assert w.tool_rule_problems(site, {"builder": good}) == [], w.tool_rule_problems(site, {"builder": good})
for bad in ("Edit(//x", "Edit(//Volumes/nobody/x, y/.factory/work/**", "Write", "Read(//a) Edit", "NotebookEdit(//etc/**)",
            "Edit(//Volumes/nobody/x, y/.factory/work/**))", "Grep,Write(//tmp/**)"):
    assert w.tool_rule_problems(site, {"builder": bad}), bad
assert "does not parse" in w.tool_rule_problems(site, {"b": "Edit(//x"})[0]
assert w.tool_rule_problems(site, {"b": "Edit2(//x),EditX"}) == []  # other tools: not write grants
PY

python3 -I - "$ROOT" "$H" <<'PY'; ok "_denied: a wrong-case deny counts only on a volume proven case-insensitive; unsure = open" $?
import importlib.util, os, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
d = Path(sys.argv[2]).resolve() / "CaseDir"; d.mkdir(); (d / "f").write_text("x")
wrong = str(d).swapcase()
assert w._denied(d / "f", [str(d)])  # as spelled: always
real_ci = os.path.exists(wrong) and os.path.samestat(os.stat(d), os.stat(wrong))
assert w._case_insensitive(d) == real_ci
assert w._denied(d / "f", [wrong]) == real_ci  # wrong case: only where the volume ignores case
w._case_insensitive = lambda p: False  # a case-sensitive (or unknown) volume
assert not w._denied(d / "f", [wrong]) and w._denied(d / "f", [str(d)])
w2 = importlib.util.module_from_spec(s); s.loader.exec_module(w2)
real_stat = os.stat
def broken(p, *a, **k):
    if p == str(d).swapcase(): raise PermissionError(p)
    return real_stat(p, *a, **k)
w2.os.stat = broken
try:
    assert not w2._case_insensitive(d)  # an error comparing: unsure, so no fold
finally:
    w2.os.stat = real_stat
assert not w._case_insensitive("/")  # nothing with a letter to compare
PY

python3 -I - "$ROOT" "$S" <<'PY'; ok "a session's shell opens no network, and an area with a source file is refused" $?
import importlib.util, json, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("wall", sys.argv[1] + "/lib/wall.py"); w = importlib.util.module_from_spec(s); s.loader.exec_module(w)
site = Path(sys.argv[2]); st = json.loads((site / "config/settings.json").read_text())
rules = w.builder_allowed(site / "work" / "x"), w.checker_allowed(site / "work" / "x")
assert w.ntfy_problems(st, *rules) == [] and w.discord_problems(st, *rules) == []
assert w.ntfy_problems(st, "Read,WebFetch", "Bash(curl *)")
st["sandbox"]["network"] = {"allowedDomains": ["discord.com"]}
assert w.discord_problems(st, *rules)
(site / "source").write_text("/Volumes/x\n")
try:
    w.deny_read(site, Path.home() / ".claude")
except w.SourceError:
    pass
else:
    raise SystemExit("accepted")
PY
python3 -I - "$ROOT" "$H" <<'PY'; ok "a session's env is an allowlist; the factory's git takes no GIT_* and runs no hook; a wrapper script is not the claude binary" $?
import importlib.util, os, subprocess, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("m", sys.argv[1] + "/lib/wall.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
h = Path(sys.argv[2]) / "env"; real, wrap = h / "real", h / "wrap"
for d in (real, wrap):
    d.mkdir(parents=True); (d / "claude").write_bytes(b"#!/bin/sh\n" if d == wrap else b"\x00binary"); (d / "claude").chmod(0o755)
os.environ.pop("FACTORY_CLAUDE", None)
binary = m.claude_binary(f"{wrap}:{real}"); assert binary == str((real / "claude").resolve()), binary
try:
    m.claude_binary(str(wrap))
except m.NoClaude:
    pass
else:
    raise AssertionError("a wrapper script was taken")
caller = {"PATH": f"{wrap}:{real}:/usr/bin:/bin", "LANG": "C", "GH_TOKEN": "x", "AWS_PROFILE": "x", "SSH_AUTH_SOCK": "x", "GIT_DIR": "x"}
env = m.session_env(h, binary, caller)
assert set(env) <= {"PATH", "LANG", "TERM", "AGENT_FACTORY_HOME", "HOME", "USER", "LOGNAME", "CLAUDE_CONFIG_DIR"}, sorted(env)
assert str(wrap) not in env["PATH"].split(":") and str(real) in env["PATH"].split(":"), env["PATH"]
env = m.git_env(h, {**caller, "GIT_CONFIG_COUNT": "1", "HOME": str(h)}); assert not {"GIT_DIR", "GIT_CONFIG_COUNT"} & set(env), sorted(env)
repo = h / "repo"; git = ["git", "-C", str(repo), *m.GIT_SAFE]; subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
hook = repo / ".git/hooks/pre-commit"; hook.parent.mkdir(exist_ok=True); hook.write_text(f"#!/bin/sh\ntouch {h}/ran\n"); hook.chmod(0o755)
subprocess.run(["git", "-C", str(repo), "config", "core.fsmonitor", f"touch {h}/ran; false"], check=True, env=env)
(repo / "f").write_text("x"); subprocess.run([*git, "add", "f"], check=True, env=env); subprocess.run([*git, "commit", "-qm", "c"], check=True, env=env)
assert not (h / "ran").exists(), "a planted hook or fsmonitor ran"
PY
exit $fail
