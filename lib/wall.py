"""The wall around a session: the settings its area gives it, the env it starts from, and which `claude` binary runs. Used by
delivery/session.py, setup/install.py and bin/factory-login (standard library only). `site_dir` is the area's state folder,
<area>/.factory (lib/area.py); "the installer" is the person whose Mac account the factory runs in.

The settings are wall_settings(). The functions that judge settings (reach(), foreign_grants(), tool_rule_problems(),
ntfy_problems(), discord_problems()) are what tests/test_lib_wall.sh checks them with.

Every Claude Code setting named here was checked against code.claude.com/docs (settings,
settings-reference, memory, permissions, sandbox-reference, cli-reference) and the installed
2.1.341 on 2026-12-16.
"""

import hashlib
import importlib.util
import os
import re
from pathlib import Path

# env a session may inherit from the caller: nothing else (no tokens, no SSH agent, no AWS_*)
ENV_ALLOW = ("PATH", "LANG", "TERM")
# the only factory variable a session gets (no plugin skill, agent or role reads any other)
FACTORY_ENV = ("AGENT_FACTORY_HOME",)


# every git call the factory makes outside a sandbox: no hooks, no fsmonitor, no pager, no attributes file,
# no gc, objects checked on the way in. Only ever run in a bare repo of the factory's own, which no session can reach.
GIT_SAFE = [
    "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.pager=cat",
    "-c", "core.attributesFile=/dev/null", "-c", "gc.auto=0", "-c", "transfer.fsckObjects=true",
    "-c", "protocol.ext.allow=never",
]  # fmt: skip


def git_env(site_dir, caller=None):
    """Env for those git calls: no GIT_* from the caller, no system config, the area's own gitconfig."""
    caller = os.environ if caller is None else caller
    env = {k: v for k, v in caller.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(Path(site_dir) / "gitconfig"),
        GIT_PAGER="cat", GIT_TERMINAL_PROMPT="0", LC_ALL="C",
        GIT_AUTHOR_NAME="Agent Factory", GIT_AUTHOR_EMAIL="factory@localhost",
        GIT_COMMITTER_NAME="Agent Factory", GIT_COMMITTER_EMAIL="factory@localhost",
    )  # fmt: skip
    return env


class NoClaude(Exception):
    pass


def home_of(site_dir):
    """The factory home. An area's state is not directly in it: that is <area>/.factory (lib/area.py)."""
    return Path(os.environ.get("AGENT_FACTORY_HOME") or Path.home() / ".agent-factory")


GIT_DENY = ["Bash(git push *)", "Bash(gh *)", "Bash(git merge *)"]
# a session never posts to a message service: no fetch of, and no network command naming, Discord or ntfy.sh
DISCORD_DENY = [
    "WebFetch(domain:discord.com)",
    "WebFetch(domain:discordapp.com)",
    "Bash(curl *discord*)",
    "Bash(wget *discord*)",
    "Bash(python3 *discord*)",
]
NTFY_DENY = ["WebFetch(domain:ntfy.sh)", "Bash(curl *ntfy.sh*)", "Bash(wget *ntfy.sh*)", "Bash(python3 *ntfy.sh*)"]


# every factory session: only MCP servers from this (empty) config, none from ~/.claude.json, .mcp.json or
# a plugin (cli-reference --strict-mcp-config / --mcp-config, which takes a JSON string)
MCP_ARGS = ["--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']


def area_plugin(site_dir):
    """The area's own pinned plugin copy, <area>/.factory/plugin (lib/plugincopy.py): what its sessions load
    (--plugin-dir), read-only to them (denyWrite and an Edit deny rule; re-opened for reading)."""
    return Path(site_dir) / "plugin"


# The wall names no other area: a session's sandbox denies every root an area or a person's
# files can be under, then re-opens only its own area's folders and what plain tools need. No other area is ever
# named, so a sibling area (anywhere under these roots) or an outer area holding this one is unreadable. Not "/tmp":
# denying that link breaks the Bash tool's own files (it is /private/tmp, denied anyway).
DENY_ROOTS = ("/Users", "/Volumes", "/private", "/opt", "/home", "/srv", "/mnt")
TOOL_READ = ("/opt/homebrew", "/private/etc", "/private/var/select")  # re-opened for reading only


def tool_scratch():
    """The Bash tool's own scratch folder (its cwd file and output files; one per Mac user, shared by every area's
    sessions: it holds paths and tool output, never an area's files). Re-opened for reading and writing.
    The per-user temp folder (user_temp) is NOT re-opened: it is shared by every area and holds the factory's own
    files; sessions get TMPDIR and CLAUDE_CODE_TMPDIR = the area's shell/tmp instead."""
    return [f"/private/tmp/claude-{os.getuid()}"]


def session_temp(workdir):
    """The temp folder of the session kept in `workdir`, for a role that must not write the shared scratch folder
    (tool_scratch). Short, and its own: the Bash tool keeps its cwd file and output files under the CLAUDE_CODE_TMPDIR
    of the claude process, and for a long path (one inside an area) falls back to the shared folder, so every command
    of a session that may not write there ends as failed (seen on 2.1.356). One name per session, so that what a
    killed session left can be removed."""
    return Path("/private/tmp") / f"af-{hashlib.sha256(str(workdir).encode()).hexdigest()[:8]}"


def user_temp():
    """The per-user temp folder (getconf DARWIN_USER_TEMP_DIR, /var/folders/../T), every spelling. The sandbox lets
    every command write there by default (settings-reference sandbox.filesystem.allowWrite: "the per-user temp
    directory"), so it is shared by every area: denyWrite closes it (deny_write), reach() counts it as a write grant.
    Not on macOS: none. Unknown on macOS: all of /var/folders (fails closed)."""
    if os.uname().sysname != "Darwin":
        return []
    try:
        t = os.confstr(65537)  # _CS_DARWIN_USER_TEMP_DIR (sys/unistd.h)
    except (OSError, ValueError):
        t = None
    t = (t or "").rstrip("/")
    if not t.startswith("/var/folders/") and not t.startswith("/private/var/folders/"):
        t = "/private/var/folders"
    return path_variants(t)


# work/pyproject.toml, written with the area: uv looks for a workspace root in every folder above a project, and above
# work/<id> is the area, which the wall hides (uv would stop with "Operation not permitted"). This file is the root it
# finds first: an empty workspace that excludes every folder, so each clone stands alone. Sessions cannot write it.
STOP_FILE = '# Written by the factory: stops uv looking for a workspace above a clone. Do not edit.\n[tool.uv.workspace]\nmembers = []\nexclude = ["*"]\n'
PYTHON_DIR_FILE = "python-dir"  # <area>/.factory/config/python-dir: uv's managed-Python folder, looked up when the area is set up
PYTHON_ENTRY = re.compile(r"(cpython|pypy|graalpy)-.+|\.(lock|temp|cache|gitignore)")  # what a uv Python folder holds


def python_dir_problem(path, site_dir, installer=None):
    """Why `path` may not be granted as uv's managed-Python folder ('' if it may). It must exist and look like one (every
    entry cpython-*, pypy-*, graalpy-*, .lock, .temp, .cache or .gitignore); never a denied root (/Users, /Volumes ...),
    HOME (either spelling), or a folder that holds or sits inside anything the wall hides (deny_read: the installer's
    config, ~/Projects, credentials, the factory home, the area and its sources), the area or the factory home."""
    import pwd

    p = Path(path)
    if not p.is_absolute() or not p.is_dir():
        return f"{path} is not a folder"
    p = p.resolve()
    try:
        bad = [e.name for e in p.iterdir() if not PYTHON_ENTRY.fullmatch(e.name)]
    except OSError as e:
        return f"{p} cannot be read: {e}"
    if bad:
        return f"{p} is not a uv Python folder (it holds {bad[0]!r})"
    homes = {Path.home().resolve(), Path(os.environ.get("HOME") or Path.home()).resolve(), Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()}
    broad = [Path(r).resolve() for r in DENY_ROOTS] + sorted(homes)
    if p == Path("/") or any(p == b or _under(b, [p]) for b in broad):
        return f"{p} is, or holds, a folder the wall closes ({', '.join(str(b) for b in broad if p == b or _under(b, [p]))})"
    try:
        closed = [x for x in deny_read(site_dir, installer or Path.home() / ".claude") if x not in DENY_ROOTS]
    except SourceError as e:
        return f"the area's sources cannot be read ({e})"
    closed += [str(site_dir), str(Path(site_dir).parent), str(home_of(site_dir))]
    for c in closed:
        if _under(p, [c]) or _under(c, [p]):
            return f"{p} equals, holds or sits inside {c}, which the wall closes"
    return ""


def python_dir(site_dir):
    """The managed-Python folder saved by save_python_dir (config/python-dir), if it still passes python_dir_problem, else ''.
    No uv is run here: allow_read and the prepare step both read this saved value."""
    try:
        saved = (Path(site_dir) / "config" / PYTHON_DIR_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not saved or python_dir_problem(saved, site_dir):
        return ""
    return str(Path(saved).resolve())


def save_python_dir(site_dir, installer=None):
    """Look up uv's managed-Python folder (outside every sandbox), check it, save it in the area's config/
    (an empty file when there is none or it fails the checks). Returns (old saved value, new value, why not or '')."""
    f = Path(site_dir) / "config" / PYTHON_DIR_FILE
    try:
        old = f.read_text(encoding="utf-8").strip()
    except OSError:
        old = ""
    new, why = _sandbox().uv_python_dir(), ""
    if new and (why := python_dir_problem(new, site_dir, installer)):
        new = ""
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists() or f.read_text(encoding="utf-8").strip() != new:
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(new + "\n", encoding="utf-8")
        os.replace(tmp, f)
    return old, new, why


def allow_read(site_dir):
    """The only places inside the denied roots a session's shell may read: this area's work/ (the throwaway
    clones sessions run in) and shell/ (with shell/tmp), its gitconfig file (git in the builder's shell fails
    without it: GIT_CONFIG_GLOBAL points there), the area's plugin copy, the Bash tool's scratch folder and
    the system folders plain tools read, and uv's managed-Python folder (read-only: the prepared .venv's python
    links into it; only that folder, never ~/.local/share/uv or the uv cache; never in allow_write). Never
    config/ (the login) or a repo/."""
    site_dir = Path(site_dir)
    managed = python_dir(site_dir)
    return [
        str(site_dir / "work"),
        str(site_dir / "shell"),
        str(site_dir / "gitconfig"),
        str(area_plugin(site_dir)),
        *tool_scratch(),
        *TOOL_READ,
        *([managed] if managed else []),
    ]


def allow_write(site_dir):
    """Where a session's shell may write: its own work/, shell/tmp (its TMPDIR) and the tool scratch. Never the rest
    of shell/: it is ZDOTDIR, and a start file planted there (.zshenv, .zshrc ...) would run in every later session
    of the area, the checker's too."""
    return [str(Path(site_dir) / "work"), str(Path(site_dir) / "shell" / "tmp"), *tool_scratch()]


# the area's zsh start files (ZDOTDIR = shell/): read-only, never writable by a session
SHELL_RC = (".zshenv", ".zprofile", ".zshrc", ".zlogin", ".zlogout")


def stop_file(site_dir):
    return Path(site_dir) / "work" / "pyproject.toml"


def deny_write(site_dir):
    """sandbox.filesystem.denyWrite: the area's plugin copy (every path spelling), each of the area's
    zsh start files, with the compiled .zwc copy zsh prefers when it is newer, and the per-user temp folder (a
    default write location shared by every area; sessions use shell/tmp). Not shell/ as a whole: denyWrite wins
    over an allowWrite folder inside it, so it would also close shell/tmp, the sessions' TMPDIR. The set-up
    refuses an area inside the per-user temp folder (uncovered). Each path is written as given and as its real
    path (path_variants): the sandbox matches a deny only as spelled, never through a link or the /private alias, and
    reach() judges a deny the same way (_denied)."""
    rc = [Path(site_dir) / "shell" / f"{f}{z}" for f in SHELL_RC for z in ("", ".zwc")]
    own = [v for p in [area_plugin(site_dir), *rc, stop_file(site_dir)] for v in path_variants(p)]
    return list(dict.fromkeys([*own, *user_temp()]))


_PRIVATE = ("/tmp", "/var", "/etc")  # macOS: links to /private/tmp, /private/var, /private/etc


def _keys(path):
    """Every spelling of `path` the sandbox treats as the same place, for comparing: as given, with
    '..' and '//' folded (normpath) and with links resolved (realpath), each with and without the /private alias,
    case-folded (APFS here is case-insensitive). More spellings only ever widen a match."""
    p = os.fspath(path)
    out = set()
    for c in (p, os.path.realpath(p)):
        c = os.path.normpath("/" + c.lstrip("/")) if c.startswith("/") else os.path.normpath(c)
        out.add(c)
        for a in _PRIVATE:
            if c == a or c.startswith(a + "/"):
                out.add("/private" + c)
            elif c == "/private" + a or c.startswith("/private" + a + "/"):
                out.add(c[len("/private") :])
    return {x.casefold() for x in out}


def _under(path, roots):
    """True if any spelling of `path` is one of `roots` or inside one (see _keys)."""
    keys = _keys(path)
    rk = {r for root in roots for r in _keys(root)}
    return any(k == r or k.startswith(r.rstrip("/") + "/") for k in keys for r in rk)


def _case_insensitive(path):
    """True only if the volume(s) holding `path` surely ignore case: the deepest existing folder of `path` that has a
    letter is the same file (os.stat) when spelled with every letter's case swapped. Unsure (nothing to compare, an
    error, a case-sensitive volume anywhere on the way): False."""
    p = os.path.realpath(os.fspath(path))
    while p not in ("/", ""):
        if os.path.lexists(p):
            break
        p = os.path.dirname(p)
    if p.swapcase() == p:
        return False
    try:
        return os.path.samestat(os.stat(p), os.stat(p.swapcase()))
    except OSError:
        return False


def _denied(path, denies):
    """True if `path` is surely under one of `denies` (folders from _deny_root), judged narrowly: the
    sandbox honours a deny only as it is spelled, not through a link or the /tmp, /var, /etc -> /private alias (a
    deny on /tmp/x leaves /private/tmp/x writable). So only the path's real path counts, against each deny entry with
    '..' and '//' folded but no link resolved and no alias added. A deny that matches only when case is folded counts
    only on a volume that surely ignores case (_case_insensitive): unsure = no match, the path stays open.
    Narrower than the sandbox, never wider: a deny never looks stronger than it is."""
    rp = os.path.realpath(os.fspath(path))
    folded = None
    for d in denies:
        dn = os.path.normpath(d).rstrip("/")
        if rp == dn or rp.startswith(dn + "/") or dn == "":
            return True
        rf, df = rp.casefold(), dn.casefold()
        if rf == df or rf.startswith(df + "/"):
            if folded is None:
                folded = _case_insensitive(rp)
            if folded:
                return True
    return False


# Folders the sandbox lets every command write without any setting (settings-reference, sandbox.filesystem:
# "/tmp/claude and ~/.npm/_logs"; the working directory and $TMPDIR are inside work/ and shell/tmp here)
DEFAULT_WRITE = ("/tmp/claude", "/private/tmp/claude", "~/.npm/_logs")
_GLOB = re.compile(r"[*?\[]")


def _grant_root(entry, rule=False):
    """The folder a granting entry covers at most: '//x' absolute, '/x' absolute in a sandbox list but relative to
    the project in a permission rule (rule=True), '~/x' home; a glob widens to the folder before it; a relative
    entry has an anchor this check cannot know, so it covers everything ('/'). Fails closed: never narrower than
    the real grant (permissions docs, Read and Edit: '//path' absolute, '/path' project-relative)."""
    if rule and entry.startswith("/") and not entry.startswith("//"):
        return "/"
    s = entry[1:] if entry.startswith("//") else entry
    if s.startswith("~"):
        s = os.path.expanduser(s)
    if not s.startswith("/"):
        return "/"
    m = _GLOB.search(s)
    if m:
        s = s[: m.start()]
        s = s if s.endswith("/") else os.path.dirname(s)
    return s.rstrip("/") or "/"


def _deny_root(entry):
    """The folder a denying entry surely covers, or None if this check cannot be sure (relative, or a glob other
    than a trailing /**): an unsure deny is left out, so it never makes a path look safer than it is."""
    s = entry[1:] if entry.startswith("//") else entry
    if s.startswith("~"):
        s = os.path.expanduser(s)
    s = s.removesuffix("/**")
    if not s.startswith("/") or _GLOB.search(s):
        return None
    return s.rstrip("/") or "/"


def _rule_grants(rules):
    """Paths of the Edit(...), Write(...) and NotebookEdit(...) allow rules (a bare one: everything)."""
    out = []
    for r in rules:
        m = re.fullmatch(r"(Edit|Write|NotebookEdit)(?:\((.*)\))?", r.strip(), re.DOTALL)
        if m:
            out.append("/" if m.group(2) is None else _grant_root(m.group(2), rule=True))
    return out


def _wall_lists(settings):
    """denyRead, allowRead, allowWrite, denyWrite, additionalDirectories, permissions.allow; None when the sandbox
    is missing, not enabled or has filesystem isolation off, or any of them is not a list of strings."""
    sb = settings.get("sandbox") if isinstance(settings, dict) else None
    fs = sb.get("filesystem") if isinstance(sb, dict) else None
    perms = settings.get("permissions", {}) if isinstance(settings, dict) else None
    if not isinstance(fs, dict) or sb.get("enabled") is not True or fs.get("disabled") or not isinstance(perms, dict):
        return None
    lists = [fs.get(k, []) for k in ("denyRead", "allowRead", "allowWrite", "denyWrite")]
    lists += [perms.get(k, []) for k in ("additionalDirectories", "allow")]
    if not all(isinstance(x, list) and all(isinstance(y, str) for y in x) for x in lists):
        return None
    return lists


def write_grants(settings):
    """Every folder a session may write by a grant (before denyWrite), as absolute paths; ['/'] if the settings
    cannot be read (fail closed). See reach()."""
    lists = _wall_lists(settings)
    if lists is None:
        return ["/"]
    _, _, allow_w, _, add, rules = lists
    return [_grant_root(x) for x in [*allow_w, *add, *DEFAULT_WRITE, *user_temp()]] + _rule_grants(rules)


def foreign_grants(settings, site_dir):
    """Entries that re-open a folder beyond this area's own and the shared tool folders: another area could be there.
    A read grant (allowRead) is judged against what the wall re-opens for reading (allow_read); a write grant
    (allowWrite, additionalDirectories, an Edit/Write allow rule) only against what it lets a session write
    (allow_write and the sandbox's own defaults), so a write grant on a folder that is only readable (/opt/homebrew,
    the area's gitconfig or shell/) is foreign too. Unreadable settings: one entry saying so (fail closed)."""
    lists = _wall_lists(settings)
    if lists is None:
        return ["the sandbox settings cannot be read (sandbox off, or a list that is not a list of paths)"]
    _, allow_r, allow_w, _, add, rules = lists
    mine_r = [_grant_root(x) for x in allow_read(site_dir)]
    mine_w = [_grant_root(x) for x in [*allow_write(site_dir), *DEFAULT_WRITE]]
    out = [f"{x} (allowRead)" for x in allow_r if not _under(_grant_root(x), mine_r)]
    for name, entries in (("allowWrite", allow_w), ("additionalDirectories", add)):
        out += [f"{x} ({name})" for x in entries if not _under(_grant_root(x), mine_w)]
    out += [f"{r} (permissions.allow)" for r in rules for g in _rule_grants([r]) if not _under(g, mine_w)]
    return out


def split_rules(rules):
    """The rules of one --allowedTools value: split at commas and spaces outside parentheses (a path in a rule may hold
    either). An unbalanced ')' or '(' keeps the rest in one fragment, which then does not parse."""
    out, cur, depth = [], "", 0
    for c in rules:
        if c in ", \t\n" and depth == 0:
            if cur:
                out.append(cur)
            cur = ""
            continue
        depth += 1 if c == "(" else -1 if c == ")" and depth > 0 else 0
        cur += c
    return [*out, cur] if cur else out


def _balanced(rule):
    """True if every '(' in `rule` is closed by a later ')' and no ')' comes without one."""
    depth = 0
    for c in rule:
        depth += 1 if c == "(" else -1 if c == ")" else 0
        if depth < 0:
            return False
    return depth == 0


_WRITE_TOOL = re.compile(r"(Edit|Write|NotebookEdit)(?![A-Za-z0-9_])")


def tool_rule_problems(site_dir, allowed):
    """Write grants a session gets on its command line: the Edit(...), Write(...) and NotebookEdit(...)
    rules of each role's --allowedTools (`allowed`: {role: comma-joined rules}, as builder_allowed
    makes them), split outside parentheses (split_rules). Each must stay inside what the wall lets a session
    write (allow_write); a bare one, a relative one or one beyond is a problem, and so is a fragment that starts like
    one of these tools but does not parse as a whole rule (fail closed)."""
    mine = allow_write(site_dir)
    out = []
    for role, rules in allowed.items():
        for r in split_rules(rules):
            if _WRITE_TOOL.match(r) and (not _rule_grants([r]) or not _balanced(r)):
                out.append(f"{role} --allowedTools {r} does not parse as one rule (a write grant this check cannot judge)")
            out += [f"{role} --allowedTools {r} writes beyond this area's own folders" for g in _rule_grants([r]) if not _under(g, mine)]
    return out


def reach(settings, path):
    """(readable, writable) of `path` for a session, by the settings' own lists (one write model).

    Writable: under a write grant and under no denyWrite entry. The grants are sandbox.filesystem.allowWrite,
    permissions.additionalDirectories (settings-reference sandbox.filesystem.allowWrite: sandboxed commands write
    "beyond the working directory, the per-user temp directory, and the directories you've added with --add-dir,
    /add-dir, or permissions.additionalDirectories"), the paths of Edit(...) allow rules ("Claude Code adds ...
    Edit allow and deny rules to allowWrite and denyWrite"; Write(...) counted too) and the sandbox's own defaults.
    denyWrite blocks writes "including paths inside a directory that is otherwise writable" (settings-reference
    sandbox.filesystem.denyWrite). Pages: https://code.claude.com/docs/en/settings-reference#sandbox-filesystem,
    https://code.claude.com/docs/en/sandbox-reference#permission-rules-that-change-sandbox-access (2026-12-17).
    Edit deny rules also become denyWrite, but only explicit denyWrite entries count here (never optimistic).

    Readable: re-opened by allowRead, or under no denyRead entry, or an additional directory (the file tools
    read there), or writable by a grant (sandbox-reference: a location "is also readable if you ... grant write
    access to it"). A re-opened folder beats a denied one even where the sandbox keeps a nested deny (too open,
    never too closed).

    A grant matches however the path is spelled (_under, wide); a deny only as the sandbox honours it (_denied,
    narrow): both err towards "reachable".

    Fails closed: no sandbox, a sandbox not enabled, filesystem isolation off, or any of these settings that is
    not a list of strings: (True, True)."""
    lists = _wall_lists(settings)
    if lists is None:
        return True, True
    deny_r, allow_r, _, deny_w, add, _ = lists
    grants = write_grants(settings)
    denied_w = [d for d in (_deny_root(x) for x in deny_w) if d]
    writable = _under(path, grants) and not _denied(path, denied_w)
    opened = [_grant_root(x) for x in [*allow_r, *add]] + grants
    denied_r = [d for d in (_deny_root(x) for x in deny_r) if d]
    readable = _under(path, opened) or not _denied(path, denied_r)
    return readable, writable


def uncovered(area):
    """Why the wall would not cover an area at this path ('' = covered): it must be under a denied root and not
    inside a folder open to every area (the Bash tool's scratch folder, the system folders tools read, the
    sandbox's default write folders /tmp/claude and ~/.npm/_logs, and the per-user temp folder: denyWrite closes it
    to writes, but every area's sessions may read it, a default write location), nor in the folder above it,
    nor inside (or at) a folder named .factory (another area's state)."""
    if not _under(area, DENY_ROOTS):
        return f"{area} is not under any folder the wall denies ({', '.join(DENY_ROOTS)}): put the area under one"
    if _under(area, user_temp()):
        return f"{area} is inside the per-user temp folder ({user_temp()[0]}), which every area's sessions may read: put the area elsewhere"
    up = [os.path.dirname(t) for t in user_temp()]  # /var/folders/xx/yyy: T/ and the per-user cache C/
    if up and _under(area, up):
        return f"{area} is inside the per-user folder that holds the temp folder ({up[0]}): put the area elsewhere"
    for spelling in dict.fromkeys([os.fspath(area), os.path.realpath(os.fspath(area))]):
        if any(part.casefold() == ".factory" for part in Path(spelling).parts):
            return f"{area} is inside another area's state folder (.factory): put the area elsewhere"
    shared = [*tool_scratch(), *TOOL_READ, *(_grant_root(x) for x in DEFAULT_WRITE)]
    if _under(area, shared):
        return f"{area} is inside a folder every area's sessions may read or write ({', '.join(shared)}): put the area elsewhere"
    return ""


def abs_rule(path):
    """Rule path for an absolute folder: '//abs/path/**' (permissions docs: '//' = absolute)."""
    return f"/{path}/**"


def path_variants(path):
    p = Path(path)
    return sorted({str(p), str(p.resolve())})


def above(site_dir):
    """Folders strictly above site_dir/repo, nearest first."""
    cwd = Path(site_dir) / "repo"
    out = []
    for base in (cwd, cwd.resolve()):
        for p in base.parents:
            if str(p) not in out:
                out.append(str(p))
    return out


def md_excludes(site_dir, installer):
    """claudeMdExcludes: the installer's own files, then any CLAUDE.md / rules above the area."""
    home = str(Path.home())
    ex = [
        f"{installer}/CLAUDE.md",
        f"{home}/CLAUDE.md",
        f"{home}/CLAUDE.local.md",
        f"{installer}/rules/**",
    ]
    for d in above(site_dir):
        base = "" if d == "/" else d
        ex += [
            f"{base}/CLAUDE.md",
            f"{base}/CLAUDE.local.md",
            f"{base}/.claude/CLAUDE.md",
        ]
        ex.append(f"{base}/.claude/rules/**")
    return list(dict.fromkeys(ex))


class SourceError(Exception):
    """An area with a `source` file, which this version cannot read: the wall cannot be built."""


def site_sources(site_dir):
    """Fail closed: a `source` file names a folder the wall would have to deny, and nothing here can read it."""
    if os.path.lexists(Path(site_dir) / "source"):
        raise SourceError(f"{Path(site_dir) / 'source'} is there: an area of an earlier version cannot be used")
    return []


def deny_read(site_dir, installer):
    user = Path.home()
    paths = [
        *DENY_ROOTS, installer, user / "Projects", user / ".ssh", user / ".config" / "gh", user / ".aws",
        home_of(site_dir), user / ".agent-factory", Path(site_dir).parent, Path(site_dir) / "repo",
    ]  # fmt: skip
    return list(dict.fromkeys([*(str(p) for p in paths), *site_sources(site_dir)]))


def wall_settings(site_dir, installer):
    """The settings of an area's sessions; set_up_area in delivery/session.py writes them."""
    site_dir = Path(site_dir)
    deny = ["SendMessage", "ListAgents", *GIT_DENY, *NTFY_DENY, *DISCORD_DENY]
    for p in [*path_variants(installer), *path_variants(site_dir / "repo")]:
        deny += [f"Read({abs_rule(p)})", f"Edit({abs_rule(p)})"]
    for p in path_variants(area_plugin(site_dir)):  # the area's plugin copy: read, never written
        deny.append(f"Edit({abs_rule(p)})")
    deny += [
        f"Edit(/{p})" for p in path_variants(stop_file(site_dir))
    ]  # a file: '//abs/path' (no /**)  # Edit covers every write tool; Claude Code warns a Write(...) rule never matches
    return {
        "permissions": {
            "deny": list(dict.fromkeys(deny)),
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            # the file tools may also use the area's shell/tmp; never the rest of shell/ (its zsh
            # start files run in every later session) and never the plugin copy: an additional directory is
            # also a sandbox write grant. Claude Code loads the plugin itself (--plugin-dir), and a
            # session's shell still reads it through allowRead.
            "additionalDirectories": [str(site_dir / "shell" / "tmp")],
        },
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": True,
            # sandboxed commands (cat, grep, python3 ...) read nothing of the other areas:
            # their folders, the factory home, ~/Projects, credentials, and any repo/ beside work/.
            # Only this area's work/ and shell/ and its plugin copy are re-opened.
            "filesystem": {
                "denyRead": deny_read(site_dir, installer),
                "allowRead": allow_read(site_dir),
                "allowWrite": allow_write(site_dir),
                "denyWrite": deny_write(site_dir),
            },
        },
        "claudeMdExcludes": md_excludes(site_dir, installer),
        # never load or download what is on the installer's claude.ai account (every area shares the
        # account): settings-reference syncClaudeAiPlugins / syncClaudeAiSkills (user settings)
        "syncClaudeAiPlugins": False,
        "syncClaudeAiSkills": False,
        # claude.ai connectors (the installer's Gmail, Drive, Slack ...) are fetched into every session
        # unless this is true ("true in any settings file wins"); also no Artifact tool (publishes to
        # claude.ai) and no Remote Control (settings-reference enableArtifact, disableRemoteControl)
        "disableClaudeAiConnectors": True,
        "enableArtifact": False,
        "disableRemoteControl": True,
        "env": {
            "GIT_CONFIG_GLOBAL": str(site_dir / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "ZDOTDIR": str(site_dir / "shell"),
            "GH_CONFIG_DIR": str(site_dir / "gh"),
            "TMPDIR": str(site_dir / "shell" / "tmp"),
            "CLAUDE_CODE_TMPDIR": str(site_dir / "shell" / "tmp"),
            # uv opens its cache even for `uv run --frozen --no-sync`; its default (~/.cache/uv) is behind the wall
            "UV_CACHE_DIR": str(site_dir / "shell" / "tmp" / "uv-cache"),
        },
    }


# ---------------------------------------------------------------- the session


def _is_script(path):
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"#!"
    except OSError:
        return True


def claude_binary(env_path=None, pinned=None):
    """The real claude binary: FACTORY_CLAUDE, else the first `claude` on PATH that is not a
    shell-script wrapper (e.g. a terminal's hook shim), resolved through symlinks. `pinned` "" leaves FACTORY_CLAUDE out."""
    pinned = os.environ.get("FACTORY_CLAUDE") if pinned is None else pinned
    if pinned:
        return str(Path(pinned).resolve())
    if env_path is None:
        env_path = os.environ.get("PATH", "")
    for d in env_path.split(os.pathsep):
        cand = Path(d) / "claude" if d else None
        if cand and cand.is_file() and os.access(cand, os.X_OK):
            real = cand.resolve()
            if not _is_script(real):
                return str(real)
    raise NoClaude(
        "no real claude binary found on PATH (only wrapper scripts or none). Set FACTORY_CLAUDE to the path of the real claude binary."
    )


def clean_path(path, binary):
    """PATH without folders whose `claude` is something other than the pinned binary."""
    keep = []
    for d in path.split(os.pathsep):
        c = Path(d) / "claude" if d else None
        if c and c.exists() and str(c.resolve()) != binary:
            continue
        keep.append(d)
    return os.pathsep.join(keep)


def real_login_names():
    """The installer's real HOME, USER and LOGNAME: Claude Code's macOS keychain lookup needs them
    (a session with another HOME, or no USER, says "Not logged in"). USER comes from the
    account database when the caller's env lacks it."""
    home = str(Path.home())
    user = os.environ.get("USER") or ""
    if not user:
        try:
            import pwd

            user = pwd.getpwuid(os.getuid()).pw_name
        except (ImportError, KeyError, OSError):
            user = ""
    logname = os.environ.get("LOGNAME") or user
    return home, user, logname


def session_env(site_dir, binary, caller=None):
    """The env a session starts from: an allowlist, never the caller's whole env.
    HOME, USER and LOGNAME are the installer's real ones (for the login); the wall does not rest
    on HOME. git, zsh and gh keep the area's files through the env in the area's settings, which wins."""
    caller = os.environ if caller is None else caller
    env = {k: caller[k] for k in ENV_ALLOW if k in caller}
    env["PATH"] = clean_path(env.get("PATH", "/usr/bin:/bin"), binary)
    real_git = Path(_sandbox().git_binary()).parent  # the real git first: the /usr/bin shim asks xcrun, whose cache is walled off
    if str(real_git) != "/usr/bin":
        env["PATH"] = f"{real_git}:{env['PATH']}"
    for k in FACTORY_ENV:
        if k in caller:
            env[k] = caller[k]
    home, user, logname = real_login_names()
    env["HOME"] = home
    if user:
        env["USER"] = user
    if logname:
        env["LOGNAME"] = logname
    env["CLAUDE_CONFIG_DIR"] = str(Path(site_dir) / "config")
    return env


def _sandbox():
    spec = importlib.util.spec_from_file_location("sandbox_wall", Path(__file__).resolve().parent / "sandbox.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def scoped_rules(tool, folder):
    return [f"{tool}({abs_rule(p)})" for p in path_variants(folder)]


def builder_allowed(repo):
    """--allowedTools for the builder: path-scoped, never a bare Read/Write/Edit/Bash."""
    rules = []
    for t in ("Read", "Write", "Edit"):
        rules += scoped_rules(t, repo)
    rules += [
        "Grep", "Glob",
        "Bash(git add *)", "Bash(git commit *)", "Bash(git status *)", "Bash(git diff *)",
        "Bash(git log *)", "Bash(git checkout *)", "Bash(git branch *)",
        "Bash(python3 *)", "Bash(bash tests/*)", "Bash(ls *)", "Bash(grep *)", "Bash(cat *)",
    ]  # fmt: skip
    return ",".join(rules)


def ntfy_problems(settings, builder_rules, checker_rules, rules=None):
    """Why a session could reach ntfy.sh (or another channel host, see discord_problems), or []: the deny rules
    are there and no allow rule opens the network."""
    rules = NTFY_DENY if rules is None else rules
    sb = settings.get("sandbox")
    sb = sb if isinstance(sb, dict) else {}
    out = []
    if sb.get("enabled") is not True:
        out.append("sandbox.enabled is not true")
    if sb.get("allowUnsandboxedCommands") is not False:
        out.append("sandbox.allowUnsandboxedCommands is not false")
    if sb.get("network"):  # no allowedDomains or other network setting: the sandbox then opens no network at all
        out.append("sandbox.network is set (a session's shell could reach a host)")
    deny = (settings.get("permissions") or {}).get("deny") or []
    out += [f"permissions.deny lacks {x!r}" for x in rules if x not in deny]  # extra, never enough alone
    for who, rules in (("builder", builder_rules), ("checker", checker_rules)):
        bad = [x for x in rules.split(",") if x.split("(")[0] in ("WebFetch", "WebSearch") or re.match(r"Bash\((curl|wget|nc|ssh)\b", x)]
        out += [f"the {who} may use {x}" for x in bad]
    return out


def discord_problems(settings, builder_rules, checker_rules):
    """Why a session could reach discord.com (the same sandbox checks as ntfy, plus the Discord string rules)."""
    return ntfy_problems(settings, builder_rules, checker_rules, DISCORD_DENY)
