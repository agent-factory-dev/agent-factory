"""factory triage --dry-run --from-file IDEAS.jsonl [--config SITE.yaml]

Sends every idea of the file through triage's rules and the real triager model, and prints where each would go. It reads and
writes nothing on GitHub, and writes no event and no file. One idea per line: the `idea` shape of lib/v1/control/contracts.py (title, what,
why, target_repo, scores), and `source`. The ideas come in one after the other, so a later one can be a duplicate of an earlier one.
The config is the template unless --config names a copy of a site's own; that is how its bars and weights are tuned."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from lib import claude_result
from lib.v1.control import config
from lib.v1.control.contracts import CONFIDENCE, SOURCE, STATE, VALUE, ContractError, utcnow, validate
from lib.v1.delivery import models
from lib.v1.ideas import triage

help = "show where triage would send the ideas of a file (--dry-run --from-file IDEAS.jsonl [--config SITE.yaml])"

TEMPLATE = triage.BRIEF.parents[2] / "templates" / "v1" / "site-config.yaml"
PAID = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")  # the session runs on the owner's subscription, never on a key


class Stop(Exception):
    """The model cannot be reached at all, so asking on is no use."""


def ask(cfg, text):
    """One question to the triager model: no tools, no settings, an empty folder. Its answer as JSON; ContractError when it has none."""
    cmd = [os.environ.get("FACTORY_CLAUDE") or "claude", "-p", "--safe-mode", "--tools", "", "--no-session-persistence"]
    cmd += ["--output-format", "json", *models.session_args(cfg, triage.ROLE)]
    env = {k: v for k, v in os.environ.items() if k not in PAID}
    with tempfile.TemporaryDirectory() as empty:
        try:
            limit = cfg["triage"]["session_seconds"]
            r = subprocess.run(cmd, input=text, cwd=empty, env=env, check=False, capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            raise ContractError(f"no answer in {limit} s") from None
        except OSError as e:
            raise Stop(f"cannot run claude: {e}") from e
    got = claude_result.parse(r.stdout, r.stderr, r.returncode)
    if got.kind == "unknown":  # no answer this time
        raise ContractError(got.why)
    if got.kind != "ok":  # a usage limit, no login, Claude is down
        raise Stop(got.why)
    try:
        return json.loads(got.text[got.text.find("{") : got.text.rfind("}") + 1])
    except ValueError:
        raise ContractError(f"not JSON: {got.text!r}"[:200]) from None


def read(path):
    """The file's ideas as new Inbox items, numbered by line."""
    items = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        try:
            row = json.loads(line)
            idea = validate("idea", row)
        except ValueError as e:
            raise ContractError(f"{path} line {n}: {e}") from None
        text = f"### What\n\n{idea['what']}\n\n### Why\n\n{idea['why']}"
        source = row.get("source") or SOURCE.AGENT_IN_WORK
        rated = idea["scores"] if source == SOURCE.YOU else {}  # as in filing: only the owner's scores count
        own = {triage.SCORES[k]: v for k, v in rated.items() if v is not None}
        items.append(triage.Item(n, idea["title"], text, repo=idea["target_repo"], source=row.get("source"), fields=own))
    return items


def dry_run(cfg, new, ask, out):
    """Route the items in order, in memory. Returns the counts."""
    items, counts = {}, Counter()
    owned = {me.number for me in new if CONFIDENCE in me.fields}
    for me in new:
        me.status, items[me.number] = STATE.INBOX, me
        near = triage.near(cfg, me, items, utcnow())
        question, shown = triage.prompt(me, near), [i.number for i in near]
        for _ in range(2):  # one retry, as in the stage
            try:
                d = triage.decide(cfg, me, validate("triage-result", ask(cfg, question)), items, shown)
                break
            except ContractError as e:
                d, why = None, e
        if d is None:
            route, said = "stays in Inbox", f"no valid answer: {why}"
        elif d.into:
            me.status, me.into = d.to, d.into.number
            route, said = f"{d.to} (duplicate)", f"of #{d.twin.number}{_gain(cfg, d.into) if d.into.number not in owned else ''}"
        elif d.nitpick:
            chores = _chores(items, me, len(new))
            chores.text += triage.chores_line(me, d.value) + "\n"
            total = triage.chores_value(chores.text)
            chores.status, me.status, me.into = triage.route(cfg, total, chores.source), d.to, chores.number
            route, said = f"{d.to} (nitpick)", f"Value {d.value:g}, into {chores.title}, now Value {total:g} in {chores.status}"
        else:
            me.status = d.to
            me.fields = {**{triage.SCORES[k]: v for k, v in d.scores.items()}, VALUE: d.value}
            route, said = d.to, ", ".join(f"{k} {v}" for k, v in d.scores.items()) + f", Value {d.value:g}"
        counts[route] += 1
        if d and d.related:
            counts["with a Related link"] += 1
            said += "; related: " + ", ".join(f"#{n}" for n in d.related)
        print(f"#{me.number:<3} {route:<19} {me.title}  [{said}]", file=out, flush=True)
    return counts


def _chores(items, me, last):
    title = triage.chores_title(me.repo)
    found = next((i for i in items.values() if i.title == title and triage.takes_lines(i, me)), None)
    if found is None:
        number = max(last, *items) + 1
        found = items[number] = triage.Item(number, title, status=STATE.INBOX, repo=me.repo, source=me.source)
    return found


def _gain(cfg, survivor):
    """The survivor gains Confidence and may move up. A Chores ticket or one with no scores yet gains nothing."""
    have = survivor.fields.get(CONFIDENCE)
    if triage.chores_repo(survivor) or have is None:
        return ""
    before, survivor.fields[CONFIDENCE] = survivor.status, triage.more(have)
    survivor.fields[VALUE] = triage.value(cfg, survivor.scores)
    if before in triage.WAITING:
        survivor.status = triage.route(cfg, survivor.fields[VALUE], survivor.source)
    moved = f", {before} -> {survivor.status}" if before != survivor.status else ""
    return f", which now has Confidence {survivor.fields[CONFIDENCE]}{moved}"


def run(args):
    p = argparse.ArgumentParser(prog="factory triage", allow_abbrev=False)
    p.add_argument("--dry-run", action="store_true", required=True, help="the only mode: the loop does the real triage")
    p.add_argument("--from-file", required=True, metavar="IDEAS.jsonl")
    p.add_argument("--config", default=TEMPLATE, metavar="SITE.yaml")
    o = p.parse_args(args)
    try:
        cfg = config.parse(Path(o.config).read_text(encoding="utf-8"), str(o.config))
        if not cfg["triage"]:
            raise config.ConfigError(f"{o.config} has no `triage` group; copy it from {TEMPLATE}")
        new = read(o.from_file)
        counts = dry_run(cfg, new, ask, sys.stdout)
    except (OSError, config.ConfigError, ContractError, Stop) as e:
        print(f"factory triage: {e}", file=sys.stderr)
        return 1
    print(f"\n{len(new)} ideas, nothing written")
    for route, n in sorted(counts.items(), key=lambda c: -c[1]):
        print(f"  {n:>3}  {route}")
    return 0
