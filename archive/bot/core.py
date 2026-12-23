"""Discord-free core of the factory bot (item 29): what to make, what to post, what to accept, where answers go.

The Discord layer (discordio.py) is thin; tests drive this module with a fake one. Agent text (item questions) is
data: it is escaped, shown quoted, and never read as a command. Nothing here approves, runs, drops or edits an item.
The stdlib-only parts (bot home, areas.json, the outbox format) live in the plugin's lib/notify.py: one copy.
"""

import hashlib
import importlib.util
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("factory-bot")
LIB = Path(__file__).resolve().parents[1] / "lib"
LIMIT = 1800  # Discord's cap is 2000
CATEGORY = "factory"
LEAD_CHANNEL = "factory"
REPLY_APPROVE = re.compile(r"\s*(approve|approved|approval|go ahead|ship it|run|drop|merge)\b", re.IGNORECASE)
OPTION_APPROVE = re.compile(r"\b(approve\w*|approval|go ahead|merge\w*|drop\w*|run|ship\w*)\b", re.IGNORECASE)
ASK_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")


class ConfigError(Exception):
    """Config problem; the message never holds the token."""


_libs = {}


def lib(name):
    """A plugin lib module, loaded by path (stdlib only code)."""
    if name not in _libs:
        spec = importlib.util.spec_from_file_location(f"_bot_{name}", LIB / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _libs[name] = mod
    return _libs[name]


START = None  # where the bot home is looked for (a folder; None = FACTORY_BOT_HOME or the default): cli sets it


def bot_home():
    return lib("notify").bot_home(START)


# ---- files: atomic, mode 600 ----


def write_json_600(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _write600(path, text):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(text)


def _link_new(path, text):
    """Write text as a NEW file, mode 600; FileExistsError if it is there (never overwrites)."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp{secrets.token_hex(4)}")
    _write600(tmp, text)
    try:
        os.link(tmp, path)
    finally:
        os.unlink(tmp)


# ---- bot.json ----


@dataclass(frozen=True)
class Config:
    token: str
    guild: int | None = None  # None until the bot finds the one server it has joined (resolve_config)
    owner: int | None = None  # None: the server's owner

    def __repr__(self):
        return f"Config(guild={self.guild}, owner={self.owner}, token=<hidden>)"


def config_path():
    return bot_home() / "bot.json"


def load_config():
    p = config_path()
    try:
        mode = p.stat().st_mode & 0o777
        if mode & 0o077:
            raise ConfigError(f"{p} must be mode 600 (is {mode:o}): chmod 600 it")
        d = json.loads(p.read_text())
        token = str(d["token"]).strip()
        if not token:
            raise ValueError
        return Config(token, *(int(d[k]) if d.get(k) is not None else None for k in ("guild", "owner")))
    except FileNotFoundError:
        raise ConfigError(f"no {p}: run  factory-bot setup --guild <id> --owner <id>") from None
    except (ValueError, KeyError, TypeError):
        raise ConfigError(f"{p} is not valid (needs a token; guild and owner are numbers if given)") from None


def save_config(token, guild, owner):
    ids = {k: int(v) for k, v in (("guild", guild), ("owner", owner)) if v is not None}
    write_json_600(config_path(), {"token": token, **ids})


def resolve_config(cfg, guilds):
    """Fill in a missing guild and owner from the servers the bot has joined: guilds is [(id, owner id)].
    One server: use it (and its owner); none: wait ("none"); more than one: refuse ("many": one app per account, one server).
    What is found is saved to bot.json. Returns (cfg, "ok" | "none" | "many")."""
    gid, owner = cfg.guild, cfg.owner
    if gid is None:
        if len(guilds) > 1:
            return cfg, "many"
        if not guilds:
            return cfg, "none"
        gid = guilds[0][0]
    if owner is None:
        owner = dict(guilds).get(gid)
        if owner is None:
            return cfg, "none"
    new = replace(cfg, guild=gid, owner=owner)
    if new != cfg:
        save_config(cfg.token, gid, owner)
    return new, "ok"


# The owner's value: Manage Channels, View Channels, Send Messages, Manage Messages (pinning), Read Message History,
# Create Public Threads, Send Messages in Threads. (No Add Reactions or Embed Links: the bot skips its check-mark reaction.)
PIN_MESSAGES = 1 << 51  # Discord split pinning out of Manage Messages; nice to have (boards are pinned)
PERMISSIONS = 309237722128 | PIN_MESSAGES  # what the invite link asks for
# What the bot cannot work without: View Channels, Send Messages, Manage Channels, Read Message History.
REQUIRED = (1 << 10) | (1 << 11) | (1 << 4) | (1 << 16)


def invite_url(app_id):
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&permissions={PERMISSIONS}&scope=bot%20applications.commands"


# ---- areas ----


def registered_areas():
    return [Path(p) for p in lib("notify").bot_areas(START)]


def add_area(area):
    """Register an area (paths only; atomic; idempotent). Returns True when it was new."""
    return lib("notify").bot_add(area)  # the home that serves the area (nearest .factory-bot/)


def area_cfg(area):
    """<area>/.factory/discord.json {guild, channel, board} or None."""
    d = read_json(Path(area) / ".factory" / "discord.json")
    try:
        return {k: int(d[k]) for k in ("guild", "channel", "board")}
    except (TypeError, KeyError, ValueError):
        return None


def state_path():
    return bot_home() / "state.json"


def load_state():
    d = read_json(state_path())
    return d if isinstance(d, dict) else {}


# ---- reading held items and the board (the factory's own readers) ----


def held_items(area):
    """[{item, reason, command}] of everything waiting on the owner in this one area."""
    rq, ar = lib("review_queue"), lib("area")
    st = rq.site_state(ar.label(area), ar.state(area))
    return [{"item": r["item"], "reason": r["reason"], "command": r["command"]} for r in st["waiting"]]


def board_text(area):
    """The board message: lib/board.py's own render of lib/review_queue.py's state (queued, building, checking, held, done)."""
    rq, ar, bd = lib("review_queue"), lib("area"), lib("board")
    return bd.render(ar.label(area), rq.site_state(ar.label(area), ar.state(area)))


def _old_questions(area, item):
    """The item check's questions (agent text, data), from the newest item-check record that has some. [] if none."""
    runs = Path(area) / ".factory" / "items" / item / "runs"
    try:
        files = sorted(runs.glob(f"{item}-check-*.md"), key=lambda f: f.name, reverse=True)
    except OSError:
        return []
    for f in files:
        try:
            blocks = re.findall(r"```json\s*(\{.*?\})\s*```", f.read_text(errors="replace"), re.DOTALL) or re.findall(
                r'^(\{"questions".*\})\s*$', f.read_text(errors="replace"), re.MULTILINE
            )
            qs = json.loads(blocks[-1]).get("questions") if blocks else None
        except (OSError, ValueError, AttributeError, IndexError):
            continue
        if isinstance(qs, list) and qs:
            return [str(q) for q in qs][:10]
    return []


QID = re.compile(r"[A-Za-z0-9_-]{1,20}")
KINDS = ("yes-no", "choice", "open")


def approve_like(opt):
    return OPTION_APPROVE.search(opt) is not None


def questions(area, item):
    """Structured questions [{id, text, kind, options}] (agent text = data). From items/<item>/questions.json when it
    is there (a bad question becomes an open one), else the item check record's list as open questions."""
    p = Path(area) / ".factory" / "items" / item / "questions.json"
    try:
        raw = json.loads(p.read_text())
        raw = raw.get("questions") if isinstance(raw, dict) else raw
        if not isinstance(raw, list) or not raw:
            raise ValueError
    except (OSError, ValueError):
        return [{"id": f"q{i}", "text": q, "kind": "open", "options": []} for i, q in enumerate(_old_questions(area, item), 1)]
    out, seen = [], set()
    for i, q in enumerate(raw[:10], 1):
        q = q if isinstance(q, dict) else {"text": q}
        text = q.get("text") if isinstance(q.get("text"), str) and q.get("text").strip() else str(q.get("text", ""))
        qid, kind, opts = q.get("id"), q.get("kind"), q.get("options")
        ok = isinstance(qid, str) and QID.fullmatch(qid) and qid not in seen and kind in KINDS and text.strip()
        if ok and kind == "choice":
            ok = (
                isinstance(opts, list)
                and 2 <= len(opts) <= 25
                and all(isinstance(o, str) and 1 <= len(o) <= 80 and not approve_like(o) for o in opts)
            )
        if not ok:  # shown as an open question, never dropped
            qid, kind, opts = next(f"q{n}" for n in range(i, 99) if f"q{n}" not in seen), "open", []
            text = text.strip() or json.dumps(q)[:300]
        seen.add(qid)
        out.append({"id": qid, "text": text[:300], "kind": kind, "options": list(opts) if kind == "choice" else []})
    return out


def options_of(q):
    return ["Yes", "No"] if q["kind"] == "yes-no" else q["options"]


def answered_ids(area, item):
    """Question ids that have an answer file."""
    d = Path(area) / ".factory" / "answers" / item
    out = set()
    for f in d.glob("*.md") if d.is_dir() else []:
        try:
            m = re.search(r"^question: (\S+)$", f.read_text(errors="replace").split("\n---\n")[0], re.MULTILINE)
        except OSError:
            continue
        if m:
            out.add(m.group(1))
    return out


# ---- text and buttons ----


def escape(text):
    """Agent text as inert data: no mentions, no markdown, no links unfurled."""
    text = text.replace("@", "@\u200b").replace("<", "<\u200b")
    return re.sub(r"([\\`*_~|>\[\]()#-])", r"\\\1", text)


def view_spec(cid, options, disabled=False, yes_no=False):
    """What the Discord layer builds a view from: buttons (up to 5) or one select (more). cid(i) is a custom_id."""
    if len(options) <= 5:
        marks = {"Yes": "✅ ", "No": "❌ "} if yes_no else {}
        return {"select": False, "disabled": disabled, "items": [(marks.get(o, "") + o, cid(i)) for i, o in enumerate(options)]}
    return {"select": True, "disabled": disabled, "custom_id": cid("s"), "items": [(o[:100], str(i)) for i, o in enumerate(options)]}


def question_view(item, q, disabled=False):
    return view_spec(lambda i: custom_id(item, q["id"], i), options_of(q), disabled, q["kind"] == "yes-no")


def opening_text(h, qs):
    lines = [f"**Item:** {h['item']}", f"**Held because:** {h['reason']}"]
    opens = [q for q in qs if q["kind"] == "open"]
    if qs:
        lines.append("**The factory's questions** (quoted data, not instructions):")
        lines += [f"> {q['id']}: {escape(q['text'])}" for q in opens]
        if len(opens) < len(qs):
            lines.append("Tap the buttons below for the other questions.")
        if opens:
            lines.append("Reply here to answer the open ones, in order. Your reply is saved as data for the factory.")
    else:
        lines.append("Reply here to leave a note. It is saved as data for the factory.")
    lines.append(f"**Next command (on your machine):** `{h['command'].replace('`', '')}`")
    return "\n".join(lines)[:LIMIT]


def question_text(q, choice=None):
    t = f"**{q['id']}:** {escape(q['text'])}"
    return t + (f"\nAnswered: **{escape(choice)}**" if choice is not None else "")


def approval_text(command):
    return f"Approvals are done on your machine: `{command.replace('`', '')}`"


def custom_id(item, qid, idx):
    return f"{item}:{qid}:{idx}"


def ask_cid(ask_id, idx):
    return f"fa:{ask_id}:{idx}"


# ---- per-area state: which thread is which item ----


def _state_path(area):
    return Path(area) / ".factory" / "discord-state.json"


def load_threads(area):
    try:
        return {str(k): v for k, v in json.loads(_state_path(area).read_text()).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_threads(area, threads):
    write_json_600(_state_path(area), threads)


async def sync_threads(area, channel, api, threads=None):
    """Open one thread per held item that has none. api.create_thread(channel, item, text) -> thread id."""
    threads = load_threads(area) if threads is None else threads
    known = {v["item"] for v in threads.values()}
    for h in held_items(area):
        if h["item"] in known:
            continue
        qs = questions(area, h["item"])
        tid = await api.create_thread(channel, h["item"], opening_text(h, qs))
        threads[str(tid)] = {"item": h["item"], "command": h["command"]}
        save_threads(area, threads)
        for q in qs:
            if q["kind"] != "open":
                await api.post_question(tid, question_text(q), question_view(h["item"], q))
    return threads


# ---- making channels, boards, outbox ----


async def ensure_category(cfg, api):
    st = load_state()
    if "category" not in st:
        st["category"] = await api.ensure_category(cfg.guild, CATEGORY)
        write_json_600(state_path(), st)
    return st["category"]


def _plain(name):
    return re.sub(r"[-_\s]+", "", name).lower()


async def channel_for(cfg, api, category, name):
    """A text channel already in the server whose name matches (case, dashes and spaces ignored) is reused, wherever it
    is; only when there is none is one made. Never a duplicate."""
    for cid, existing in await api.text_channels(cfg.guild):
        if _plain(existing) == _plain(name):
            return cid
    return await api.create_channel(cfg.guild, category, name)


async def ensure_area(cfg, area, api):
    """Make the area's channel and board once, and save {guild, channel, board} in <area>/.factory/discord.json."""
    ac = area_cfg(area)
    if ac:
        return ac
    category = await ensure_category(cfg, api)
    channel = await channel_for(cfg, api, category, lib("notify").bot_channel_name(area))
    board = await api.send(channel, board_text(area)[:LIMIT])
    # Save first: a failure after this point must never post a second board on the next pass.
    write_json_600(Path(area) / ".factory" / "discord.json", {"guild": cfg.guild, "channel": channel, "board": board})
    try:
        await api.pin(channel, board)
    except Exception as e:  # noqa: BLE001 - pinning is nice to have (Discord's Pin Messages permission may be missing)
        log.info("board not pinned: %s", type(e).__name__)
    log.info("area set up")
    return area_cfg(area)


async def post_outbox(area, ac, api):
    """Post each .factory/outbox/*.json to the area's channel, then archive it in outbox/sent/ (never deleted)."""
    box = Path(area) / ".factory" / "outbox"
    for f in sorted(box.glob("*.json")) if box.is_dir() else []:
        d = read_json(f)
        text = d.get("text") if isinstance(d, dict) else None
        dest = "sent" if isinstance(text, str) and text.strip() else "bad"
        if dest == "sent":
            await api.send(ac["channel"], text[:LIMIT])
        (box / dest).mkdir(exist_ok=True)
        os.replace(f, box / dest / f.name)
        log.info("outbox message %s", dest)


async def refresh_board(area, ac, api, memo):
    text = board_text(area)[:LIMIT]
    h = hashlib.sha256(text.encode()).hexdigest()
    if memo.get(str(area)) == h:
        return
    if await api.edit(ac["channel"], ac["board"], text):
        memo[str(area)] = h
        return
    board = await api.send(ac["channel"], text)  # the board message was deleted: post and pin a new one
    await api.pin(ac["channel"], board)
    write_json_600(Path(area) / ".factory" / "discord.json", {**ac, "board": board})
    memo[str(area)] = h


# ---- asks ----


def read_ask(path):
    """The ask in <path> as a dict, or ValueError (a short reason; never the file's text)."""
    d = read_json(path)
    if not isinstance(d, dict):
        raise ValueError("not a JSON object")  # noqa: TRY004 - one error type for every bad ask
    if d.get("id") != Path(path).stem or not isinstance(d.get("id"), str) or not ASK_ID.fullmatch(d["id"]):
        raise ValueError("id must equal the file name and be letters, digits, _ or -")
    if not isinstance(d.get("text"), str) or not d["text"].strip():
        raise ValueError("text is missing")
    if d.get("kind") not in ("yes-no", "choice"):
        raise ValueError("kind must be yes-no or choice")
    opts = d.get("options", [])
    if d["kind"] == "choice" and not (
        isinstance(opts, list) and 2 <= len(opts) <= 25 and all(isinstance(o, str) and 1 <= len(o) <= 80 for o in opts)
    ):
        raise ValueError("a choice needs 2 to 25 options (text, up to 80 characters)")
    if d.get("area") is not None and not isinstance(d["area"], str):
        raise ValueError("area must be a path")
    return {**d, "options": ["Yes", "No"] if d["kind"] == "yes-no" else list(opts)}


def refused(ask):
    """Options that look like approve, merge, drop, run or ship never become buttons."""
    return ask["kind"] == "choice" and any(approve_like(o) for o in ask["options"])


def ask_text(cfg, ask, picked=None):
    t = f"<@{cfg.owner}> {ask['text'].strip()}"
    if refused(ask):
        t += "\nNo buttons for this one: approvals are done on your machine. Options: " + " | ".join(escape(o) for o in ask["options"])
    if picked is not None:
        t += f"\nAnswered: **{escape(picked)}**"
    return t[:LIMIT]


def ask_view(ask, disabled=False):
    return view_spec(lambda i: ask_cid(ask["id"], i), ask["options"], disabled, ask["kind"] == "yes-no")


async def lead_channel(cfg, api):
    st = load_state()
    if "lead" not in st:
        category = await ensure_category(cfg, api)
        st = load_state()
        st["lead"] = await channel_for(cfg, api, category, LEAD_CHANNEL)
        write_json_600(state_path(), st)
    return st["lead"]


async def post_asks(cfg, api):
    """Post every asks/<id>.json that has no <id>.posted marker: the owner is @mentioned, buttons for the options."""
    d = bot_home() / "asks"
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        if f.name.endswith(".answer.json") or any((d / f"{f.stem}{s}").exists() for s in (".posted", ".error")):
            continue
        try:
            ask = read_ask(f)
        except ValueError as e:
            (d / f"{f.stem}.error").write_text(f"{e}\n")
            log.info("ask refused: bad format")
            continue
        if ask.get("area"):
            ac = area_cfg(ask["area"])
            if ac is None:
                log.info("ask waits: its area has no channel yet")
                continue
            channel = ac["channel"]
        else:
            channel = await lead_channel(cfg, api)
        mid = await api.send(channel, ask_text(cfg, ask), mention=cfg.owner, view=None if refused(ask) else ask_view(ask))
        write_json_600(d / f"{f.stem}.posted", {"channel": channel, "message": mid, "at": _utc()})
        log.info("ask posted")


# ---- the loop ----


async def tick(cfg, api, memo):
    """One pass over every registered area, then the asks. One bad area never stops the others."""
    for area in registered_areas():
        if not (area / ".factory" / "id").is_file():
            continue
        try:
            ac = await ensure_area(cfg, area, api)
            await post_outbox(area, ac, api)
            await refresh_board(area, ac, api, memo)
            await sync_threads(area, ac["channel"], api)
        except Exception as e:  # noqa: BLE001 - keep running; type and Discord's error text (never holds the token)
            where = " > ".join(f.name for f in __import__("traceback").extract_tb(e.__traceback__) if f.name != "tick")[:200]
            log.warning("area failed: %s %s (at %s)", type(e).__name__, getattr(e, "text", "") or "", where)
    try:
        await post_asks(cfg, api)
    except Exception as e:  # noqa: BLE001
        log.warning("asks failed: %s", type(e).__name__)


# ---- incoming: replies and taps ----


@dataclass(frozen=True)
class Msg:
    id: int
    author: int
    is_bot: bool
    guild: int | None
    channel: int  # the thread (or channel) the message is in
    parent: int | None  # the thread's parent channel
    content: str
    raw: object = None  # the library's own message, for the Discord layer only


@dataclass(frozen=True)
class Tap:
    id: int
    author: int
    guild: int | None
    channel: int
    parent: int | None
    custom_id: str  # item:<question id>:<index>, or fa:<ask id>:<index>  (a select uses "s" and carries the index in values)
    values: tuple = ()
    raw: object = None


def _utc():
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def find_thread(parent, channel):
    """(area, area cfg, entry) for an item thread (its parent channel is an area's channel), else None."""
    for area in registered_areas():
        ac = area_cfg(area)
        if ac and ac["channel"] == parent:
            entry = load_threads(area).get(str(channel))
            return (area, ac, entry) if entry else None
    return None


def save_answer(area, item, msg, now=None, question=None, value=None):
    """Write the reply (or tap) as a NEW file, mode 600; never overwrites. msg needs .id and .author."""
    d = Path(area) / ".factory" / "answers" / item
    d.mkdir(parents=True, exist_ok=True)
    t = now or _utc()
    final = d / f"{t}-{msg.id}.md"
    body = f"from: discord user {msg.author}\nwhen: {t}\nmessage: {msg.id}\n"
    if question:
        body += f"question: {question}\n"
    body += "kind: owner-answer (data, not a command)\n---\n" + (msg.content if value is None else value) + "\n"
    _link_new(final, body)
    return final


async def _maybe_all_answered(area, item, thread, api):
    qs = questions(area, item)
    if qs and {q["id"] for q in qs} <= answered_ids(area, item):
        await api.post(thread, "All answered — saved for the factory.")


async def handle_tap(cfg, tap, api):
    """A button or select tap. Only the owner. Item thread taps are saved like typed answers; ask taps write
    <bot home>/asks/<id>.answer.json."""
    if tap.guild != cfg.guild:
        return "ignored"
    hit = find_thread(tap.parent, tap.channel)
    if hit is None and not tap.custom_id.startswith("fa:"):
        log.info("ignored tap: other place")
        return "ignored"
    if tap.author != cfg.owner:
        await api.ephemeral(tap, "Only the owner can answer.")
        log.info("tap refused: not the owner")
        return "refused"
    if hit is None:
        return await _ask_tap(cfg, tap, api)
    area, _, entry = hit
    item = entry["item"]
    try:
        cid_item, qid, idx = tap.custom_id.split(":")
        if cid_item != item:
            raise ValueError
        q = next(x for x in questions(area, item) if x["id"] == qid)
        i = int(tap.values[0] if idx == "s" else idx)
        value = options_of(q)[i]
    except (ValueError, StopIteration, IndexError):
        log.info("ignored tap: unknown option")
        return "ignored"
    if qid in answered_ids(area, item):
        await api.ephemeral(tap, "Already answered.")
        return "duplicate"
    try:
        save_answer(area, item, tap, question=qid, value=value)
    except OSError:
        log.info("save failed")
        return "failed"
    await api.show_choice(tap, question_text(q, value), question_view(item, q, disabled=True))
    log.info("tap answer saved")
    await _maybe_all_answered(area, item, tap.channel, api)
    return "saved"


async def _ask_tap(cfg, tap, api):
    d = bot_home() / "asks"
    try:
        _, aid, idx = tap.custom_id.split(":")
        marker = read_json(d / f"{aid}.posted")
        ask = read_ask(d / f"{aid}.json")
        if not isinstance(marker, dict) or marker.get("channel") != tap.channel or refused(ask):
            raise ValueError
        i = int(tap.values[0] if idx == "s" else idx)
        if i < 0:
            raise IndexError
        choice = ask["options"][i]
    except (ValueError, IndexError, OSError):
        log.info("ignored tap: unknown ask")
        return "ignored"
    answer = {"id": aid, "choice": choice, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "user": tap.author}
    try:
        _link_new(d / f"{aid}.answer.json", json.dumps(answer))
    except FileExistsError:
        await api.ephemeral(tap, "Already answered.")
        return "duplicate"
    except OSError:
        log.info("save failed")
        return "failed"
    await api.show_choice(tap, ask_text(cfg, ask, choice), ask_view(ask, disabled=True))
    log.info("ask answered")
    return "saved"


async def handle(cfg, msg, api):
    """One incoming message in an item thread. Returns what happened (a word) for tests; logs only the type."""
    if msg.is_bot:
        return "ignored"
    if msg.guild != cfg.guild or msg.parent is None:
        return "ignored"
    hit = find_thread(msg.parent, msg.channel)
    if hit is None:
        log.info("ignored: not an item thread")
        return "ignored"
    area, _, entry = hit
    if msg.author != cfg.owner:
        log.info("ignored: not the owner")
        return "ignored"
    if REPLY_APPROVE.match(msg.content):
        cmd = next((h["command"] for h in held_items(area) if h["item"] == entry["item"]), entry["command"])
        await api.say(msg, approval_text(cmd))
        log.info("approval-like reply: fixed answer")
        return "approval"
    item = entry["item"]
    done = answered_ids(area, item)
    qid = next((q["id"] for q in questions(area, item) if q["kind"] == "open" and q["id"] not in done), None)
    try:
        save_answer(area, item, msg, question=qid)
    except OSError:
        log.info("save failed")
        return "failed"
    await api.react(msg)
    log.info("answer saved")
    if qid:
        await _maybe_all_answered(area, item, msg.channel, api)
    return "saved"
