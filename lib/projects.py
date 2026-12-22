"""Projects and deliverables as data: a project folder holds project.md plus Dnn-*.md files with front matter.
Every function takes the folder; nothing here names a project, an area or a path (docs/projects.md)."""

import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEASE = timedelta(hours=3)
STATUSES = ("open", "claimed", "held", "done")
LIMIT_RELEASE = "release: session ended on a usage limit"  # the starter's own; not counted as a release without progress
EVENT_STAGE = {"open": "queued", "claimed": "building", "held": "held", "done": "done"}


class Fail(Exception):
    pass


def now():
    return datetime.now(UTC).replace(second=0, microsecond=0)


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%MZ")


def parse_time(s):
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def git(folder, *args):
    r = subprocess.run(["git", "-C", str(folder), *args], check=False, capture_output=True, text=True)
    if r.returncode != 0:
        hint = ""
        if any(w in r.stderr for w in ("Operation not permitted", "Permission denied", "index.lock")):
            hint = (
                "\n  git could not write. If another change is mid-commit, wait 10 s and rerun. If Claude's sandbox"
                " blocks .git (it makes .git/worktrees read-only), rerun this same command with the sandbox off"
                " (it commits only one file)."
            )
        raise Fail(f"git {' '.join(args)} failed: {r.stderr.strip()}{hint}")
    return r.stdout


def read(path):
    text = Path(path).read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        raise Fail(f"{Path(path).name}: no front matter")
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if not sep:
            continue
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            meta[k.strip()] = [x.strip() for x in v[1:-1].split(",") if x.strip()]
        else:
            meta[k.strip()] = v
    return meta, text


def write(path, text, changes, log_line):
    head, sep, body = text.partition("\n---\n")
    for k, v in changes.items():
        head, n = re.subn(rf"^{re.escape(k)}:.*$", lambda _m, k=k, v=v: f"{k}: {v}", head, count=1, flags=re.MULTILINE)
        if n == 0:
            head += f"\n{k}: {v}"
    text = head + sep + body
    if "\n## Log\n" not in text:
        text = text.rstrip("\n") + "\n\n## Log\n"
    Path(path).write_text(text.rstrip("\n") + "\n" + log_line + "\n", encoding="utf-8")


def all_items(folder):
    out = {}
    for p in sorted(Path(folder).glob("D[0-9][0-9]-*.md")):
        meta, _ = read(p)
        out[meta.get("id", p.name[:3])] = (p, meta)
    return out


def project_name(folder):
    """(project name, event area): from project.md front matter `project:` and `area:`, else the folder name."""
    pm = Path(folder) / "project.md"
    meta = read(pm)[0] if pm.is_file() else {}
    return meta.get("project") or Path(folder).name, meta.get("area") or "agent-factory"


def live(meta, t):
    exp = parse_time(meta.get("expires"))
    return meta.get("status") == "claimed" and exp is not None and exp > t


def overlaps(a, b):
    for x in a:
        for y in b:
            x2, y2 = x.rstrip("/"), y.rstrip("/")
            if x2 == y2 or x2.startswith(y2 + "/") or y2.startswith(x2 + "/"):
                return True
    return False


def why_not(did, items, t):
    """None when ready now, else the reason."""
    meta = items[did][1]
    st = meta.get("status")
    if st == "done":
        return "done"
    if st == "held":
        return f"held: {meta.get('held-reason', '')}"
    if live(meta, t):
        return f"claimed by {meta.get('claimed-by')} until {meta.get('expires')}"
    if st not in ("open", "claimed"):
        return f"status {st!r} is not one of open, claimed, held, done"
    waiting = [n for n in meta.get("needs", []) if n not in items or items[n][1].get("status") != "done"]
    if waiting:
        return "waits on " + ", ".join(waiting)
    for oid, (_, om) in items.items():
        if oid != did and live(om, t) and overlaps(meta.get("touches", []), om.get("touches", [])):
            return f"touches the same files as {oid} (claimed)"
    return None


class Lock:
    """One change at a time on this Mac: mkdir is atomic. A lock older than 2 minutes is left over and taken."""

    def __init__(self, folder):
        self.path = Path(git(folder, "rev-parse", "--show-toplevel").strip()) / ".claim.lock"

    def __enter__(self):
        for _ in range(60):
            try:
                os.mkdir(self.path)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 120:
                        os.rmdir(self.path)
                        continue
                except OSError:
                    pass
                time.sleep(1)
        raise Fail(f"another change holds {self.path} for over a minute; rerun")

    def __exit__(self, *exc):
        try:
            os.rmdir(self.path)
        except OSError:
            pass


def event(folder, did, meta, stage, doing, who, reason=None):
    fe = ROOT / "bin" / "factory-event"  # run with "-I" below
    if not fe.is_file():
        print("  (no factory-event found: no event written; the file is the record)")
        return
    name, area = project_name(folder)
    args = [sys.executable, "-I", str(fe), area, f"{name}-{did}", stage, doing, f"actor={who}", f"title={meta.get('title', did)}"]
    if reason:
        args.append(f"reason={reason}")
    r = subprocess.run(args, check=False, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"  (event not written: {r.stderr.strip()[:200]})")


def meta_log(path):
    text = read(path)[1]
    return text.split("\n## Log\n", 1)[1] if "\n## Log\n" in text else ""


def change(folder, did, who, new_status, extra, note, reason=None):
    folder = Path(folder).resolve()
    with Lock(folder):
        items = all_items(folder)
        if did not in items:
            raise Fail(f"no deliverable {did} here")
        path, meta = items[did]
        t = now()
        held_by_you = meta.get("claimed-by") == who and meta.get("status") == "claimed"
        if note == "take":
            if meta.get("status") == "held":
                log = meta_log(path)
                answered = " owner:" in log[log.rfind(": hold:") :] if ": hold:" in log else False
                if not answered:
                    raise Fail(f"{did} is held ({meta.get('held-reason')}); take it only after the owner's answer is in its Log")
            else:
                why = why_not(did, items, t)
                if why:
                    raise Fail(f"{did} is not ready: {why}")
            if meta.get("status") == "claimed" and meta.get("claimed-by") not in (None, "none", who):
                note += f" (lease of {meta.get('claimed-by')} ended {meta.get('expires')})"
        elif not held_by_you:
            raise Fail(f"{did} is not claimed by {who} (status {meta.get('status')}, by {meta.get('claimed-by')})")
        if new_status == "done":
            text = read(path)[1]
            if re.search(r"^- \[ \]", text, re.MULTILINE):
                raise Fail(f"{did}: a Done-when box is still unticked")
            proof = re.search(r"\n## Proof\n(.*?)(\n## |\Z)", text, re.DOTALL)
            body = re.sub(r"<!--.*?-->", "", proof.group(1), flags=re.DOTALL).strip() if proof else ""
            if not body:
                raise Fail(f"{did}: Proof is empty")
        changes = {"status": new_status, **extra}
        if note.startswith("take"):
            changes.update({"claimed-by": who, "claimed-at": stamp(t), "expires": stamp(t + LEASE), "held-reason": "none"})
        write(path, read(path)[1], changes, f"- {stamp(t)} {who}: {note}")
        git(folder, "add", "--", path.name)
        git(folder, "commit", "-q", "-m", f"{folder.name} {did}: {note} ({who})", "--", path.name)
        print(f"{did} -> {new_status} ({who}); committed {git(folder, 'rev-parse', '--short', 'HEAD').strip()}")
        event(folder, did, meta, EVENT_STAGE[new_status], f"{new_status}: {note}"[:200], who, reason)


def amend(folder, did, who, note, transform):
    """Edit a deliverable you hold (Log line, tick, Proof) under the lock; commit only that file."""
    folder = Path(folder).resolve()
    with Lock(folder):
        items = all_items(folder)
        if did not in items:
            raise Fail(f"no deliverable {did} here")
        path, meta = items[did]
        if not (meta.get("claimed-by") == who and meta.get("status") == "claimed"):
            raise Fail(f"{did} is not claimed by {who} (status {meta.get('status')}, by {meta.get('claimed-by')})")
        text = transform(read(path)[1])
        write(path, text, {}, f"- {stamp(now())} {who}: {note}".replace("\n", " "))
        git(folder, "add", "--", path.name)
        git(folder, "commit", "-q", "-m", f"{folder.name} {did}: {note[:60]} ({who})", "--", path.name)
        print(f"{did}: {note[:60]}; committed {git(folder, 'rev-parse', '--short', 'HEAD').strip()}")


def tick(text, n):
    boxes = list(re.finditer(r"^- \[[ xX]\]", text, re.MULTILINE))
    if not 1 <= n <= len(boxes):
        raise Fail(f"box {n} does not exist ({len(boxes)} boxes)")
    b = boxes[n - 1]
    return text[: b.start()] + "- [x]" + text[b.end() :]


def add_proof(text, proof):
    m = re.search(r"\n## Proof\n(.*?)(?=\n## |\Z)", text, re.DOTALL)
    if not m:
        raise Fail("no '## Proof' section")
    return text[: m.end(1)].rstrip("\n") + "\n\n" + proof.strip("\n") + "\n" + text[m.end(1) :]


def releases_without_progress(path):
    """Releases in the Log since the last tick, proof or owner line (the starter keeps no state: the Log is the count)."""
    n = 0
    for line in meta_log(path).splitlines():
        if re.match(r"- \S+ (?:\S+?: )?owner:", line):
            n = 0
            continue
        m = re.match(r"- \S+ \S+?: (\w+)", line)
        kind = m.group(1) if m else ""
        if kind == "release" and LIMIT_RELEASE in line:
            continue
        if kind == "release" or (kind == "take" and "(lease of " in line):  # a lapsed claim retaken counts as a release
            n += 1
        elif kind in ("tick", "proof"):
            n = 0
    return n


def release_dead(folder, did, who, usage_limit):
    """Release the claim of a session that ended without finishing (the caller holds the item lock)."""
    note = LIMIT_RELEASE if usage_limit else "release: session ended without finishing"
    change(folder, did, who, "open", {"claimed-by": "none", "expires": "none"}, note)


def hold_if_stalled(folder, did, limit):
    """Hold a ready deliverable released `limit` times with no progress; True when it was held."""
    folder = Path(folder).resolve()
    with Lock(folder):
        items = all_items(folder)
        if did not in items or why_not(did, items, now()) is not None:
            return False
        path, meta = items[did]
        if releases_without_progress(path) < limit:
            return False
        why = f"no progress after {limit} releases"
        write(
            path,
            read(path)[1],
            {"status": "held", "held-reason": why, "claimed-by": "none", "expires": "none"},
            f"- {stamp(now())} starter: hold: {why}",
        )
        git(folder, "add", "--", path.name)
        git(folder, "commit", "-q", "-m", f"{folder.name} {did}: hold: {why} (starter)", "--", path.name)
        event(folder, did, meta, "held", f"held: {why}", "starter", "stuck")
        return True


def show(folder, only_ready):
    items, t = all_items(folder), now()
    rows = []
    for did, (_, meta) in items.items():
        why = why_not(did, items, t)
        if only_ready:
            if why is None:
                rows.append(f"{did}  {meta.get('title', '')}")
            continue
        rows.append(
            f"{did}  {meta.get('status', '?'):8} {meta.get('claimed-by', 'none'):24} "
            f"{meta.get('expires', 'none'):18} {'READY' if why is None else why}"
        )
    print("\n".join(rows) if rows else "(nothing ready now)")


def check(folder):
    """List of problems (empty = well formed)."""
    folder = Path(folder)
    bad = []
    if not (folder / "project.md").is_file():
        bad.append("no project.md")
    try:
        items = all_items(folder)
    except Fail as e:
        return bad + [str(e)]
    if not items:
        bad.append("no Dnn-*.md deliverable files")
    for did, (path, meta) in items.items():
        text = read(path)[1]
        if meta.get("status") not in STATUSES:
            bad.append(f"{did}: unknown status {meta.get('status')!r}")
        for n in meta.get("needs", []):
            if n not in items:
                bad.append(f"{did}: needs {n}, which does not exist")
        for sec in ("Done when", "Proof"):
            if not re.search(rf"^## {sec}\s*$", text, re.MULTILINE):
                bad.append(f"{did}: no '## {sec}' section")
    state = {}  # cycle search over needs:

    def visit(n, trail):
        if state.get(n) == 2 or n not in items:
            return
        if state.get(n) == 1:
            bad.append("cycle in needs: " + " -> ".join([*trail[trail.index(n) :], n]))
            return
        state[n] = 1
        for m in items[n][1].get("needs", []):
            visit(m, [*trail, n])
        state[n] = 2

    for did in items:
        visit(did, [])
    return bad


def registry_path():
    home = Path(os.environ.get("AGENT_FACTORY_HOME") or Path.home() / ".agent-factory")
    return home / "projects.json"


def registered():
    try:
        data = json.loads(registry_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in data.get("projects", []) if isinstance(p, str)]


def add(folder):
    folder = Path(folder).expanduser().resolve()
    if not (folder / "project.md").is_file():
        raise Fail(f"{folder} has no project.md")
    paths = registered()
    if str(folder) not in paths:
        paths.append(str(folder))
    reg = registry_path()
    reg.parent.mkdir(parents=True, exist_ok=True)
    tmp = reg.with_name(reg.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"projects": paths}, f, indent=1)
    os.replace(tmp, reg)
    os.chmod(reg, 0o600)
    print(f"registered {folder}")


def main(argv):
    usage = (
        "usage: factory-project list [<folder>]       every deliverable (no folder: every registered project)\n"
        "       factory-project next [<folder>]       ids any session may take now\n"
        "       factory-project take|renew|release|done <folder> <Dnn> <who>\n"
        '       factory-project hold <folder> <Dnn> <who> "<why>"\n'
        '       factory-project log|proof <folder> <Dnn> <who> "<text>"   a Log line / Proof text, under the lock\n'
        "       factory-project tick <folder> <Dnn> <who> <n>            tick Done-when box n (1-based)\n"
        "       factory-project check <folder>        exit 0 when well formed\n"
        "       factory-project add <folder>          register a project folder in $AGENT_FACTORY_HOME/projects.json\n"
        "       factory-project start [--once]        start a fresh session per ready deliverable (loop; --once = one pass)\n"
        "       factory-project service install [--no-load] | status | stop   the launchd job that runs `start` at login"
    )
    if not argv:
        raise Fail(usage)
    cmd, *rest = argv
    if cmd in ("list", "next") and len(rest) <= 1:
        folders = rest or registered()
        if not folders:
            print("(no project registered: factory-project add <folder>)")
        for f in folders:
            if len(folders) > 1:
                print(f"== {f}")
            show(f, cmd == "next")
        return 0
    if cmd == "check" and len(rest) == 1:
        bad = check(rest[0])
        print("\n".join(bad) if bad else "ok: well formed")
        return 1 if bad else 0
    if cmd == "add" and len(rest) == 1:
        add(rest[0])
        return 0
    if cmd in ("take", "renew", "release", "done") and len(rest) == 3:
        folder, did, who = rest
        spec = {
            "take": ("claimed", {}, "take"),
            "renew": ("claimed", {"expires": stamp(now() + LEASE)}, "renew"),
            "release": ("open", {"claimed-by": "none", "expires": "none"}, "release"),
            "done": ("done", {"expires": "none"}, "done"),
        }[cmd]
        change(folder, did, who, spec[0], spec[1], spec[2])
        return 0
    if cmd == "log" and len(rest) == 4:
        folder, did, who, text = rest
        amend(folder, did, who, f"log: {text}", lambda t: t)
        return 0
    if cmd == "tick" and len(rest) == 4 and rest[3].isascii() and rest[3].isdigit():
        folder, did, who, n = rest
        amend(folder, did, who, f"tick {n}", lambda t: tick(t, int(n)))
        return 0
    if cmd == "proof" and len(rest) == 4:
        folder, did, who, text = rest
        amend(folder, did, who, "proof", lambda t: add_proof(t, text))
        return 0
    if cmd == "hold" and len(rest) == 4:
        folder, did, who, why = rest
        change(folder, did, who, "held", {"held-reason": why.replace("\n", " ")[:160]}, f"hold: {why}", "stuck")
        return 0
    raise Fail(usage)


def run(argv):
    try:
        sys.exit(main(argv))
    except Fail as e:
        print(f"factory-project: {e}", file=sys.stderr)
        sys.exit(1)
