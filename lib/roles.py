"""Roles (item 25b): who does each job in an area, an agent or a person. Loaded by path; stdlib only.

factory.md `settings:` (parsed by lib/recipe.py, checked by bin/factory-config with VALUES below, so recipe-check and
site-run agree): roles.builder, roles.checker, roles.merger are `agent` (default) or `person`; roles.requester is
always `person` (items come from people).

  checker = person  after building, the item is held `needs-review`; the diff is written to items/<id>/review/.
                    A person runs `site-verdict <area> <id> pass` or `site-verdict <area> <id> send-back "<why>"`
                    (bin/site-verdict writes items/<id>/verdict.json, naming the commit and attempt), then
                    `site-run <area> <id>`. A send-back counts like an agent checker's; its why is data, given to
                    the builder as the checker's reasons.
  builder = person  the item is held `needs-person`; the person commits on branch item-<id> in their own clone
                    <area>/.factory/person/<id> (never in work/, which sessions can write), then
                    `site-run <area> <id>` brings the commits out the same way as an agent's (a bundle made in the sandbox, verified, fetched): untrusted code either way.
  merger = person   merge (and export) are red: held `needs-approval` for site-approve, as today.

Every decision here reads only factory-written files (the journal, verdict.json); a verdict that does not name the
item's current commit and attempt, or cannot be read, is set aside (archive, never delete) and the item is held
for review again.
"""

import importlib.util
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

_spec = importlib.util.spec_from_file_location("records_roles", Path(__file__).resolve().parent / "records.py")
records = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(records)

VALUES = {"roles.requester": ("person",), "roles.builder": ("agent", "person"),
          "roles.checker": ("agent", "person"), "roles.merger": ("agent", "person")}  # fmt: skip
HOLDS = ("needs-review", "needs-person")  # held reasons a person clears by doing the role's work
VERDICT = "verdict.json"
WHY_MAX = 4000


def problems(cfg):
    """Why the roles settings in cfg (factory-config's flat dict) are refused: [] if fine."""
    return [f"{k} is {cfg.get(k)!r}: must be {' or '.join(v)}" for k, v in VALUES.items() if cfg.get(k) not in v]


def of(config):
    """{builder, checker, merger, requester: 'agent'|'person'} from config(key) (site-run's checked settings)."""
    return {k.split(".", 1)[1]: config(k) for k in VALUES}


def level(who, core_level):
    """A merger who is a person makes the finish action red (held needs-approval for site-approve)."""
    return "red" if who.get("merger") == "person" else core_level


def _stamp():
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _aside(path, why):
    """Keep a used or stale verdict as <name>-<why>-<time>.json (archive, never delete)."""
    if os.path.lexists(path):
        os.rename(path, path.with_name(f"verdict-{why}-{_stamp()}.json"))


def clean_why(text):
    """A person's send-back reason as data: controls (but newline and tab) shown as ?, at most WHY_MAX characters."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "?", str(text)).strip()[:WHY_MAX]


def write_verdict(home, sha, attempt, verdict, why):
    """bin/site-verdict: items/<id>/verdict.json, whole or not at all (a temp file, then a hard link, which never
    replaces a file: FileExistsError if one is there). A kill leaves at most a .verdict-*.tmp, never a half verdict."""
    data = {"verdict": verdict, "sha": sha, "attempt": int(attempt), "why": clean_why(why), "at": _stamp()}
    tmp = Path(home) / f".verdict-{_stamp()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.link(tmp, Path(home) / VERDICT)
    finally:
        tmp.unlink(missing_ok=True)


def answer(home, sha, attempt):
    """The person's verdict as a checker answer ('PASS ...' or 'SEND BACK ...' + the why, made here, never read from
    the why), or None if there is none for this commit and attempt (a stale or unreadable one is set aside)."""
    p = Path(home) / VERDICT
    if not os.path.lexists(p):
        return None
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="utf-8") as fh:
            d = json.load(fh)
        ok = isinstance(d, dict) and d.get("sha") == sha and d.get("attempt") == int(attempt)
        verdict, why = (d.get("verdict"), clean_why(d.get("why") or "")) if ok else (None, "")
    except (OSError, ValueError):
        verdict, why = None, ""
    if verdict == "pass":
        return "PASS\n\n(a person reviewed the diff and passed it)"
    if verdict == "send-back" and why:
        return f"SEND BACK\n\n(a person reviewed the diff) {why}"
    _aside(p, "stale")
    return None


def used(home):
    _aside(Path(home) / VERDICT, "used")


def review(home, item, attempt, sha, diff, site):
    """Write the diff for the person (items/<id>/review/attempt-<n>-<sha10>.diff, kept) and return
    (why, doing, waiting) for the needs-review hold."""
    d = Path(home) / "review"
    d.mkdir(exist_ok=True)
    f = d / f"attempt-{int(attempt)}-{sha[:10]}.diff"
    if not f.exists():
        f.write_text(diff, encoding="utf-8")
    cmd = f'site-verdict {site} {item} pass   (or: site-verdict {site} {item} send-back "<why>")'
    return (f"the checker is a person: read {f}, then run  {cmd}, then  site-run {site} {item}",
            f"needs review by a person (attempt {attempt}): {f.name}", f"review (person): {cmd}")  # fmt: skip


def person_dir(site_dir, item):
    """The person builder's own clone: <area>/.factory/person/<id>. Not under work/ (every session of the area may
    write there: lib/wall.py allow_write) nor any other session grant, so nothing an agent wrote is in it, and a git
    command the person runs there cannot run an agent's planted hook or fsmonitor. Made and read by the factory only
    with sandboxed git (site-run fresh_clone, collect)."""
    return Path(site_dir) / "person" / item


def ready(pdir, items, item):
    """True if the person's clone is there to use (a real folder, not a link, with .git/). Else False, after setting
    aside whatever is there (archive, never delete): a real folder is archived into runs/ (items.archive_work), then
    renamed <id>-unusable-<time>; a link or file is renamed so. The caller then makes a fresh clone."""
    p, runs = Path(pdir), Path(pdir).parent.parent / "items" / item / "runs"
    if p.is_dir() and not p.is_symlink() and (p / ".git").is_dir() and not (p / ".git").is_symlink():
        return True
    if os.path.lexists(p):
        if p.is_dir() and not p.is_symlink():
            items.archive_work(p, runs, item)
        os.rename(p, p.with_name(f"{item}-unusable-{_stamp()}"))
    return False


def retire(pdir, items, item):
    """The item is done (whatever roles.builder says now): a person's clone left in person/<id> is archived into runs/,
    then removed; if it cannot be archived it is renamed <id>-done-<time> instead (never lost). Never raises: site-run
    calls it last, after the record and the journal; a problem is only printed."""
    p = Path(pdir)
    try:
        if not os.path.lexists(p):
            return
        if items.archive_work(p, p.parent.parent / "items" / item / "runs", item):
            items.remove_tree(p)
        else:
            os.rename(p, p.with_name(f"{item}-done-{_stamp()}"))
    except Exception as e:  # noqa: BLE001  the item is done; its clone stays for a person to look at
        print(f"site-run: could not archive {p}: {e} (it is left there)", file=sys.stderr)


def build(work, item, attempt, site, again=False):
    """(why, doing, waiting) for the needs-person hold: the person's clone, the branch and what to run."""
    sb = Path(work).parent.parent / "items" / item / "send-back.txt"  # work: person_dir(), <area>/.factory/person/<id>
    note = f"; the last send-back is in {sb}" if attempt > 1 else ""
    first = "no new commits on the branch yet; " if again else ""
    why = (f"the builder is a person: {first}commit on branch item-{item} in {work}{note}; leave that folder (no shell or "
           f"editor open in it), then run  site-run {site} {item}")  # fmt: skip
    return why, f"needs a person to build (attempt {attempt}) in {work}", f"build (person): commit in {work}, then site-run {site} {item}"


def hold(run, reason, msgs, actor):
    """site-run: held for a person to do a role's work (needs-review or needs-person). Returns exit status 1."""
    why, doing, run.waiting = msgs
    return run.hold(reason, why, doing, actor=actor)


def may_resume(j, home, site, item, leftovers, die):
    """site-run, for an item held needs-review / needs-person: die (exit 2, nothing changed) unless it may run again
    now. leftovers: lib/sandbox.py's, run on the work clone (a person's shell or editor there is named, never killed)."""
    state = Path(home).parent.parent  # <area>/.factory
    sweep = lambda: leftovers(state / "locks" / f"{item}.mark", [person_dir(state, item)])
    if j.get("held_reason") == "needs-review" and not os.path.lexists(Path(home) / VERDICT):
        die(f'{item} is held needs-review: a person gives the verdict first:  site-verdict {site} {item} pass  (or send-back "<why>")')
    if j.get("held_reason") == "needs-person" and (why := sweep()[1]):
        die(f"{item}: {why}; close it, then run  site-run {site} {item}  again")


# ---- merger = person, and every red action: a person's approval (bin/site-approve writes items/<id>/approved)


def approved_sha(marker):
    m = re.fullmatch(r"approved sha: ([0-9a-f]{40})\n.*", Path(marker).read_text(encoding="utf-8"), re.DOTALL)
    if not m:
        raise ValueError(f"{marker} is not an approval")
    return m.group(1)


PREPARE_OK = "prepare-approved"  # (bin/site-approve writes this name) items/<id>/prepare-approved: site-approve --red on an item held before keeps_working


def prepare_approved(home, tip):
    """A person approved preparing keeps_working's checkout of exactly `tip` from the item's own lock (site-approve --red)."""
    try:
        return approved_sha(Path(home) / PREPARE_OK) == tip
    except (OSError, ValueError):
        return False


def approval_check(j, item, marker, tip_fn, die):
    """An approved item may go to finish only if refs/factory/<id> (tip_fn()) is exactly the commit the journal says the
    checker passed and was held for approval, and the person approved that commit. Else die (exit 2)."""
    try:
        approved, tip = approved_sha(marker), tip_fn()
    except (OSError, ValueError, RuntimeError) as e:
        die(f"cannot resume {item}: {e}")
    if approved != tip:
        die(f"cannot resume {item}: the approval ({approved[:10]}) does not match refs/factory/{item} ({tip[:10]}); "
            f"move items/{item}/approved aside and run site-approve again")  # fmt: skip
    if not records.held_for_approval(j.d, tip):
        die(f"cannot resume {item}: its journal does not show a PASS on this commit held for approval")


def used_approval(marker):
    """An approval is kept after its finish, renamed approved-used-<time> (never deleted, never used twice)."""
    if marker and marker.exists():
        os.rename(marker, marker.with_name(f"approved-used-{datetime.now(UTC).strftime(records.STAMP)}"))
