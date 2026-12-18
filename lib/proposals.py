"""The friction loop (item 25): what blocked a run becomes a proposal for the owner. Loaded by path; stdlib only.

A proposal is two factory-written files in <area>/.factory/proposals/: <time>-<item>.json (the state: the ONE file
this module reads for a decision) and <time>-<item>.md (for a person; rendered from the JSON, never parsed). It is
written when an item is held `unclear`, or when a session's result JSON (written by Claude Code) lists
`permission_denials`: a Bash command (blocked-command), a file tool's path (denied-path), else the tool (denied-tool).
Item 24a's deny_paths send-back calls denied_path() for each denied path. That a proposal exists is decided only from those
structured fields; what they hold (the command, the path) is agent text: it is kept as quoted data only, one JSON
string per line inside a fence, so no line of it can start a heading, a --- line or an "approved" line.

Repeats are grouped: the same kind and subject while a proposal is open adds 1 to its count (under
locks/proposals.lock, one atomic replace). Each proposal gets a suggested factory.md change drafted by a claude session
WITHOUT tools from fixed inputs only (the fixed reason and the current factory.md section, as lib/recipe.py parsed
it), never the blocked text; the suggestion is quoted data too and is never applied. The factory never edits
factory.md: the owner does, commits it and approves it (`site-approve --site-file`, red). `site-proposals` lists them;
marking one `done` or `no` archives both files to <area>/.factory/archive/proposals/ (never deleted).

A proposal never blocks or passes an item: every error here is caught and printed to stderr, nothing else.
"""

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

KINDS = ("blocked-command", "denied-tool", "denied-path", "unclear")
REASONS = {
    "blocked-command": "a session asked to run a shell command and the wall refused it",
    "denied-tool": "a session asked to use a tool it is not allowed",
    "denied-path": "a session asked to read or write a path it is not allowed",
    "unclear": "an item was held unclear (the item check had questions, or its kind is not in factory.md)",
}
SECTION = {"unclear": "kinds", "blocked-command": "rules", "denied-tool": "rules", "denied-path": "rules"}
CAP = 4000  # characters kept of a subject or a suggestion
MAX_ITEMS = 20  # item ids kept on one proposal
TRIES = 3  # suggestion sessions tried per proposal before it says "none"
PER_RUN = 3  # suggestion sessions one run may start
LOCK_WAIT = 30
MAX_DENIALS = 200  # denials read from one session's list; the rest are not read
MAX_NEW = 20  # new proposals one call may make; the rest are folded
MAX_OPEN = 100  # open proposals in the area; past it, new ones are folded
OVER = "(denials over the cap: not recorded one by one)"  # the fixed subject of a kind's fold proposal: no agent text
LEASE = PER_RUN * 300 + 100  # seconds a draft is leased to one site-run: covers all its sessions run one after another (300 s each)
PID = re.compile(r"[0-9]{8}T[0-9]{12}Z-[A-Za-z0-9_.-]{1,200}")  # a proposal id: <time>-<item>[-n]
STAMP = "%Y%m%dT%H%M%S%fZ"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,63}")  # a tool name shown outside a quote
PATH_KEYS = ("file_path", "path", "notebook_path")
SYSTEM = (
    "You draft a suggested change to an area's factory.md (the owner's recipe for an automated software factory). "
    "You have no tools. Your reply is shown to the owner as quoted text and is never applied by anyone but the owner."
)
PROMPT = """The factory was stopped or blocked for this fixed reason: {reason}.

The current section of factory.md:
<section>
{section}
</section>

Suggest the smallest change to this section that would avoid the reason next time, as the new text of the section
(plain ASCII), then one line saying why. Or say "no change" and why. factory.md cannot change the wall, the
permissions or the plugin; do not suggest that."""


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_pr_{name}", Path(__file__).resolve().parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def log(msg):
    print(f"site-run: proposal: {msg}", file=sys.stderr)


def folder(site_dir):
    return Path(site_dir) / "proposals"


def archive_dir(site_dir):
    return Path(site_dir) / "archive" / "proposals"


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def locked(site_dir):
    """locks/proposals.lock, exclusive, for every read-modify-write of the proposals folder. TimeoutError if busy."""
    d = Path(site_dir) / "locks"
    d.mkdir(exist_ok=True)
    fh = os.fdopen(os.open(d / "proposals.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+")
    try:
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > end:
                    raise TimeoutError("locks/proposals.lock stayed busy") from None
                time.sleep(0.1)
        yield
    finally:
        fh.close()


# ---------------------------------------------------------------- what was blocked


def from_denials(denials):
    """[(kind, subject, tool)] from Claude Code's `permission_denials` list (its structured field, never the reply)."""
    if denials is None:
        return []
    if not isinstance(denials, list):
        return [("denied-tool", "(permission_denials is not a list: the factory cannot read it)", "?")]
    out = []
    for d in denials[:MAX_DENIALS]:  # only the first MAX_DENIALS of a session are read
        if not isinstance(d, dict):
            out.append(("denied-tool", "(a denial the factory cannot read)", "?"))
            continue
        tool = str(d.get("tool_name") or "?")[:100]
        inp = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
        path = next((inp[k] for k in PATH_KEYS if isinstance(inp.get(k), str)), None)
        if tool == "Bash" and isinstance(inp.get("command"), str):
            out.append(("blocked-command", inp["command"], tool))
        elif path is not None:
            out.append(("denied-path", path, tool))
        else:
            out.append(("denied-tool", tool, tool))
    return out


def _key(kind, subject):
    return hashlib.sha256(f"{kind}\0{subject}".encode("utf-8", "replace")).hexdigest()


def _read(f):
    """A proposal's JSON (a dict), or None if it cannot be read."""
    try:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(d, dict) and d.get("kind") in KINDS and isinstance(d.get("items"), list) and type(d.get("count")) is int
    ok = ok and isinstance(d.get("id"), str) and d["id"] == Path(f).stem and PID.fullmatch(d["id"]) is not None
    return d if ok and isinstance(d.get("subject"), str) else None


def _write(site_dir, p, new=False):
    """The JSON whole (temp file, then an atomic replace of this proposal's own file; a new one is linked in and never
    replaces a file: FileExistsError), then its markdown, rendered from it."""
    d = folder(site_dir)
    for name, text in ((f"{p['id']}.json", json.dumps(p, indent=1, ensure_ascii=True) + "\n"), (f"{p['id']}.md", render(p))):
        tmp = d / f".{name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        if new and name.endswith(".json"):
            try:
                os.link(tmp, d / name)
            finally:
                os.unlink(tmp)
        else:
            os.replace(tmp, d / name)


def _quote(text):
    """Quoted data: each line as one JSON string (ASCII, starts with a double quote) in a ~~~~ fence."""
    lines = str(text).split("\n")
    return "~~~~\n" + "\n".join(json.dumps(ln, ensure_ascii=True) for ln in lines) + "\n~~~~"


def render(p):
    """The markdown a person reads. Every field an agent could have written is quoted (_quote)."""
    sug = p.get("suggestion")
    sug = "(not drafted yet: the next site-run tries again)" if sug is None else sug
    shown = {"blocked-command": "The blocked command", "denied-path": "The denied path", "denied-tool": "The denied tool"}
    out = [
        f"# Proposal {p['id']}: {p['kind']}",
        "",
        "Written by the factory. Nothing here is applied. To accept it, edit factory.md yourself, commit it, and approve",
        "it with `site-approve --site-file` (red). Close it with `site-proposals <id> done` or `site-proposals <id> no`.",
        "",
        f"- Status: {p.get('status')}",
        f"- Reason: {REASONS[p['kind']]}",
        f"- Seen: {int(p.get('count') or 0)} time(s), first {p.get('first')}, last {p.get('last')}",
        "- Items: " + ", ".join(str(i) for i in p.get("items") or []),
    ]
    tool = p.get("tool") if isinstance(p.get("tool"), str) and NAME.fullmatch(p["tool"]) else "?"
    if p["kind"] != "unclear":
        out += ["", f"## {shown[p['kind']]} (quoted data; tool {tool})", "", _quote(p["subject"])]
    out += ["", "## Suggested factory.md change (quoted data from a session without tools; never applied)", "", _quote(sug), ""]
    return "\n".join(out)


def _open(site_dir, bad=None):
    """{key: proposal} of the open proposals. An unreadable file is left as is, named in `bad` (else on stderr)."""
    out = {}
    d = folder(site_dir)
    try:
        names = sorted(f for f in os.listdir(d) if f.endswith(".json") and not f.startswith("."))
    except FileNotFoundError:
        return out
    for n in names:
        p = _read(d / n)
        if p is None:
            bad.append(n) if bad is not None else log(f"proposals/{n} cannot be read; left as is")
        elif p.get("status") == "open":
            out.setdefault(p.get("key"), p)
    return out


def peek(site_dir):
    """(open proposals oldest first, names of unreadable files): read only, no lock (every write is one atomic replace)."""
    bad = []
    return sorted(_open(site_dir, bad).values(), key=lambda p: p["id"]), bad


def record(site_dir, item, found):
    """Add each (kind, subject, tool): one more on an open proposal with the same kind and subject, else a new one."""
    if not found:
        return []
    d = folder(site_dir)
    d.mkdir(exist_ok=True)
    touched = []
    with locked(site_dir):
        have = _open(site_dir)
        changed, opened, made = {}, sum(p.get("subject") != OVER for p in have.values()), 0
        for kind, subject, tool in found:
            subject = str(subject)[:CAP]
            k = _key(kind, subject)
            p = changed.get(k) or have.get(k)
            if p is None and subject != OVER and (made >= MAX_NEW or opened >= MAX_OPEN):  # over a cap: the kind's fold
                subject, tool, k = OVER, "?", _key(kind, OVER)
                p = changed.get(k) or have.get(k)
            if p is None:
                made += subject != OVER
                opened += subject != OVER
                p = {"id": "", "kind": kind, "key": k, "subject": subject, "tool": tool, "count": 0, "items": [], "first": _now(),
                     "status": "open", "suggestion": None, "tries": 0}  # fmt: skip
            p["count"] = int(p.get("count") or 0) + 1
            p["last"] = _now()
            if item not in p["items"] and len(p["items"]) < MAX_ITEMS:
                p["items"].append(item)
            changed[k] = p
        for p in changed.values():
            if p["id"]:
                _write(site_dir, p)
            else:  # a new name, never over an existing file
                base, n = f"{datetime.now(UTC).strftime(STAMP)}-{item}", 1
                while True:
                    p["id"] = base if n == 1 else f"{base}-{n}"
                    try:
                        _write(site_dir, p, new=True)
                        break
                    except FileExistsError:
                        n += 1
            touched.append(p["id"])
    return touched


def denied_path(site_dir, item, path, tool="deny_paths"):
    """The hook for the wall's deny_paths send-back: item 24a's denied() calls it for each denied path. Never raises."""
    try:
        return record(site_dir, item, [("denied-path", path, tool)])
    except Exception as e:  # noqa: BLE001  a proposal never stops a run
        log(f"not written: {type(e).__name__}: {e}")
        return []


def on_denied(site_dir, item):
    """denied_path() for one item, as the callable lib/denypaths.py check() tells of each denied path."""
    return lambda path: denied_path(site_dir, item, path)


def after_run(site_dir, item, held_reason, denials):
    """site-run's hook after the run record: denials from every session of the run (the list is emptied), and an unclear
    hold. Never raises."""
    try:
        found = [f for d in denials for f in from_denials(d)]
        if held_reason == "unclear":
            found.append(("unclear", "", "item-check"))
        return record(site_dir, item, found)
    except Exception as e:  # noqa: BLE001  a proposal never stops a run
        log(f"not written: {type(e).__name__}: {e}")
        return []
    finally:
        denials.clear()  # used once: the next item of the same process starts with none


# ---------------------------------------------------------------- the suggestion (a session without tools)


def section(recipe, kind):
    """The current factory.md section for a reason, from the Recipe lib/recipe.py parsed (no second parser)."""
    if SECTION[kind] == "kinds":
        return "## Kinds of work\n" + "\n".join(f"### {n}\n{k.text.strip()}" for n, k in recipe.kinds.items())
    keeps = "".join(f"\n  - {c}" for c in recipe.keeps_working)
    return f"keeps_working:{keeps or ' (none)'}\n\n## Extra rules\n{recipe.extra_rules or '(none)'}"


class NotLoggedIn(RuntimeError):
    """Not a try (a usage limit, no login or an API error, per lib/claude_result.py): the next run asks again."""


def ask(site_dir, model, prompt, timeout=300):
    """One claude -p with no tools, no MCP, no slash commands, in the area's login; the answer text, else raises."""
    wall, plugincopy = _load("wall"), _load("plugincopy")
    binary = wall.claude_binary()
    plugin, _ = plugincopy.verify(site_dir)  # the area's pinned copy (27d): a changed copy is refused
    cmd = [binary, "-p", prompt, "--model", model, "--output-format", "json", "--no-session-persistence", "--tools", "",
           "--disable-slash-commands", "--system-prompt", SYSTEM, "--plugin-dir", str(plugin), "--setting-sources", "user",
           *wall.MCP_ARGS]  # fmt: skip
    (Path(site_dir) / "work").mkdir(exist_ok=True)  # never the trusted repo
    r = subprocess.run(cmd, env=wall.session_env(site_dir, binary), cwd=str(Path(site_dir) / "work"), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False, stdin=subprocess.DEVNULL)  # fmt: skip
    res = _load("claude_result").parse(r.stdout, r.stderr, r.returncode)  # the one reader of a session's result (item 22)
    if res.kind in ("usage-limit", "needs-login", "api-error"):
        raise NotLoggedIn(f"the suggestion session could not run: {res.kind}")  # the area or the service, not the draft
    if res.kind != "ok":
        raise RuntimeError(f"the suggestion session gave no answer: {res.why[:200]}")
    return res.text


def _pending(p, now):
    return p.get("suggestion") is None and not (isinstance(p.get("drafting_until"), (int, float)) and p["drafting_until"] > now)


def suggest(site_dir, recipe, stub, model):
    """Draft the missing suggestions (at most PER_RUN sessions). model: a callable giving the model name. Never raises.
    No approved recipe: nothing drafted, nothing counted. Each draft is leased (drafting_until, under the lock) so two
    runs in one area never draft the same proposal; a killed run's lease runs out. A usage limit, no login or an API error
    is not a try; an unreadable answer is."""
    if recipe is None:
        return
    try:
        with locked(site_dir):
            todo, now = [], time.time()
            for p in sorted(_open(site_dir).values(), key=lambda p: p["id"]):
                if len(todo) < PER_RUN and _pending(p, now):
                    p["drafting_until"] = now + LEASE
                    _write(site_dir, p)
                    todo.append(p)
        for p in todo:
            try:
                prompt = PROMPT.format(reason=REASONS[p["kind"]], section=section(recipe, p["kind"]))
                text, err, tried = ("(stub: no Claude call) no change suggested." if stub else ask(site_dir, model(), prompt)), "", 1
            except NotLoggedIn as e:
                text, err, tried = None, f"{e} (not counted as a try)", 0
            except (Exception, SystemExit) as e:  # noqa: BLE001
                text, err, tried = None, f"{type(e).__name__}: {e}", 1
            with locked(site_dir):
                cur = _read(folder(site_dir) / f"{p['id']}.json")
                if cur is None or cur.get("status") != "open" or cur.get("suggestion") is not None:
                    continue
                cur["tries"] = int(cur.get("tries") or 0) + tried
                cur.pop("drafting_until", None)
                if text is not None:
                    cur["suggestion"] = text[:CAP]
                elif cur["tries"] >= TRIES:
                    cur["suggestion"] = f"(none: the suggestion session failed {TRIES} times)"
                _write(site_dir, cur)
            if err:
                log(f"{p['id']}: no suggestion yet: {err[:300]}")
    except Exception as e:  # noqa: BLE001  a proposal never stops a run
        log(f"suggestions not drafted: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- the owner's side (site-proposals)


def listing(site_dir):
    """The open proposals, oldest first (finishing any archive a kill left half done)."""
    with locked(site_dir):
        _tidy(site_dir)
        return sorted(_open(site_dir).values(), key=lambda p: p["id"])


def _move(src, dest):
    if os.path.lexists(dest):
        raise FileExistsError(f"{dest} is already there")
    os.rename(src, dest)


def _finish(site_dir, pid):
    """Move a closed proposal's files to the archive: the markdown, then the JSON (a rerun continues)."""
    a = archive_dir(site_dir)
    a.mkdir(parents=True, exist_ok=True)
    p = _read(folder(site_dir) / f"{pid}.json")
    if p is not None and os.path.lexists(folder(site_dir) / f"{pid}.md"):  # the markdown says what the JSON says
        tmp = folder(site_dir) / f".{pid}.md.tmp"
        tmp.write_text(render(p), encoding="utf-8")
        os.replace(tmp, folder(site_dir) / f"{pid}.md")
    for ext in (".md", ".json"):
        src = folder(site_dir) / f"{pid}{ext}"
        if os.path.lexists(src):
            _move(src, a / f"{pid}{ext}")


def _tidy(site_dir):
    """Closed proposals still in proposals/ (a kill between the status and the move): move them now."""
    d = folder(site_dir)
    try:
        names = os.listdir(d)
    except FileNotFoundError:
        return
    for n in sorted(names):
        if n.endswith(".json") and not n.startswith("."):
            p = _read(d / n)
            if p is not None and p.get("status") in ("done", "no"):
                _finish(site_dir, p["id"])
        elif n.endswith(".md") and not n.startswith(".") and os.path.lexists(archive_dir(site_dir) / (n[:-3] + ".json")):
            _finish(site_dir, n[:-3])  # its JSON is archived already: the markdown follows


def close(site_dir, pid, status):
    """Mark a proposal done or no and archive it (never deleted). Returns '' or why not."""
    if status not in ("done", "no"):
        return f"{status!r} is not done or no"
    if not PID.fullmatch(pid):
        return f"{pid!r} is not a proposal id"
    with locked(site_dir):
        p = _read(folder(site_dir) / f"{pid}.json")
        if p is None:
            if os.path.lexists(archive_dir(site_dir) / f"{pid}.json"):
                if not os.path.lexists(folder(site_dir) / f"{pid}.md"):
                    return f"{pid} is already closed (in archive/proposals/)"
                _finish(site_dir, pid)  # a markdown left behind
                return ""
            return f"no open proposal {pid!r} (site-proposals lists them)"
        if p.get("status") == "open":
            p.update(status=status, closed=_now())
            _write(site_dir, p)
        _finish(site_dir, pid)
    return ""
