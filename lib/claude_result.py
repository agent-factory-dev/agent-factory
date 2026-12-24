"""The one reader of what `claude -p --output-format json` printed (item 22). Loaded by path; stdlib only.

Fails closed (docs/research: usage-limit-shape): the LAST line whose JSON has "type": "result" is the result
(a usage limit comes back as subtype "success" with is_error true, so is_error decides the error kinds).

  no result line, or it cannot be read        -> "unknown"     (the caller holds the item)
  is_error not exactly false                  -> "usage-limit" | "needs-login" | "api-error"
    (api-error: any other failed turn, e.g. an outage (529 Overloaded) or a missing is_error: the caller stops the
    run and leaves the item for the next run, never holds or passes it; three starts of one stage end in a stuck hold)
  is_error false, but a subtype other than "success" (or none), an empty result or a non-zero exit -> "unknown"
  is_error false, subtype success, a non-empty result, exit 0  -> "ok"

The usage-limit and login patterns only choose WHICH hold: nothing here ever turns a failed turn into a pass.
A reset time is read from a fixed epoch field, then `|<epoch>` or `resets 3:45pm` in the text; it counts only if it
is after now and at most eight days ahead (a past one would release the item at once); else none (the caller waits
BACKOFF_MINUTES).
"""

import calendar
import json
import re
import time
from dataclasses import dataclass, field

BACKOFF_MINUTES = 60  # a usage limit with no readable reset time: the item may run again this long after
USAGE_TEXT = re.compile(r"hit your .*limit|usage limit|rate limit", re.IGNORECASE)
LOGIN_TEXT = re.compile(r"not logged in|invalid api key|please run /login", re.IGNORECASE)
USAGE_ERRORS = ("usage_limit_reached", "rate_limit_error", "rate_limit")
LOGIN_ERRORS = ("authentication_failed", "no_credential", "authentication_error", "invalid_api_key")
EPOCH_TEXT = re.compile(r"\|(\d{10,13})\b")
CLOCK_TEXT = re.compile(r"\bresets\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)?\b", re.IGNORECASE)


@dataclass
class Result:
    kind: str  # ok | usage-limit | needs-login | api-error | unknown
    text: str = ""  # the result text (agent text: data, never a decision)
    tokens: int = 0
    reset: float | None = None  # epoch seconds, usage-limit only, when it could be read
    why: str = ""  # one line for a person: what was wrong (fixed fields only, plus a short tail of the output)
    raw: dict = field(default_factory=dict)
    denials: list = field(default_factory=list)  # permission_denials ([] if missing or not a list): data for item 25


def denials_of(d):
    """Claude Code's permission_denials list from a result object; [] when it is missing or not a list."""
    v = d.get("permission_denials") if isinstance(d, dict) else None
    return v if isinstance(v, list) else []


def last_result(stdout):
    """The last {"type": "result"} object printed (a whole-output JSON object counts too), or None."""
    try:
        whole = json.loads(stdout)
        if isinstance(whole, dict) and whole.get("type") == "result":
            return whole
    except ValueError:
        pass
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("type") == "result":
            return d
    return None


def _epoch(v, now):
    """A plausible reset (epoch seconds or ms, after now and at most eight days ahead), else None (a past time too)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    x = x / 1000 if x > 1e12 else x
    return x if now < x <= now + 8 * 86400 else None


def _clock(text, now):
    """`resets 3:45pm` (the host's local time): the next such moment after now, else None."""
    m = CLOCK_TEXT.search(text)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if mi > 59 or h > 23 or (ap and not 1 <= h <= 12):
        return None
    if ap:
        h = h % 12 + (12 if ap == "pm" else 0)
    t = time.localtime(now)
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, mi, 0, 0, 0, -1))
    return at if at > now else at + 86400


def reset_of(d, text, now):
    """The reset time of a usage limit, from fixed fields first, then the text; None if none is readable."""
    nested = [d, d.get("usage_limit"), d.get("rate_limit_info"), d.get("error") if isinstance(d.get("error"), dict) else None]
    for obj in nested:
        if isinstance(obj, dict):
            for k in ("resets_at", "resetsAt", "reset_at"):
                got = _epoch(obj.get(k), now)
                if got is not None:
                    return got
    m = EPOCH_TEXT.search(text)
    got = _epoch(m.group(1), now) if m else None
    return got if got is not None else _clock(text, now)


def _count(u, keys):
    u = u if isinstance(u, dict) else {}
    n = 0
    for k in keys:
        try:
            n += int(u.get(k) or 0)
        except (TypeError, ValueError, OverflowError):  # 1e999 is inf: int() overflows
            pass
    return n


def tokens_of(d):
    """The tokens of the whole session. `modelUsage` is the running total of every turn, helper session and model, as
    total_cost_usd is; `usage` is only the last turn of the main session (a background task that ends starts another
    turn), so it is read only when `modelUsage` gives no count. The two are never added."""
    models = d.get("modelUsage") if isinstance(d.get("modelUsage"), dict) else {}
    keys = ("inputTokens", "outputTokens", "cacheCreationInputTokens", "cacheReadInputTokens")
    keys_of_usage = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return sum(_count(m, keys) for m in models.values()) or _count(d.get("usage"), keys_of_usage)


def parse(stdout, stderr, code, now=None):
    """Classify one finished session (stdout and stderr as text, its exit code). See the module doc."""
    now = time.time() if now is None else now
    tail = " ".join((stdout + " " + stderr).split())[-300:]
    d = last_result(stdout)
    if d is None:
        return Result("unknown", why=f"no result line in the output (exit {code}): {tail}")
    res = _classify(d, stdout, stderr, code, now, tail)
    res.denials = denials_of(d)
    return res


def _classify(d, stdout, stderr, code, now, tail):
    result = d.get("result") if isinstance(d.get("result"), str) else ""
    if d.get("is_error") is not False:
        text = f"{result}\n{d.get('api_error') or ''}\n{stderr}"
        status, err = d.get("api_error_status"), str(d.get("api_error") or "")
        if err in USAGE_ERRORS or status == 429 or USAGE_TEXT.search(text):
            return Result("usage-limit", result, tokens_of(d), reset_of(d, text, now), f"usage limit (exit {code})", d)
        if err in LOGIN_ERRORS or status in (401, 403) or LOGIN_TEXT.search(text):
            return Result("needs-login", result, tokens_of(d), None, f"not logged in (exit {code})", d)
        if str(d.get("subtype") or "success") != "success":  # error_max_turns etc.: the agent's own run, held, not retried
            why = f"the session ended with subtype {str(d.get('subtype'))[:40]!r} (exit {code}): {tail}"
            return Result("unknown", result, tokens_of(d), None, why, d)
        why = f"the session ended with an API error (exit {code}, is_error {str(d.get('is_error'))[:20]!r}, status {str(status)[:10]}): {tail}"
        return Result("api-error", result, tokens_of(d), None, why, d)
    if d.get("subtype") not in (None, "success"):  # e.g. error_max_turns with is_error false: never a pass
        why = f"the session ended with subtype {str(d.get('subtype'))[:40]!r} (exit {code}): {tail}"
        return Result("unknown", result, tokens_of(d), None, why, d)
    if not result.strip() or code != 0:
        return Result("unknown", result, tokens_of(d), None, f"no answer (exit {code}, empty result: {not result.strip()}): {tail}", d)
    return Result("ok", result, tokens_of(d), None, "", d)


def stamp(epoch):
    """An epoch as the factory's UTC time (2026-12-17T15:45:00Z), for the journal, records and messages."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def unstamp(text):
    """The inverse of stamp(); None if the text is not one."""
    try:
        return float(calendar.timegm(time.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ"))) if text else None
    except (ValueError, OverflowError):
        return None
