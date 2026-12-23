"""The Discord bot, inside the loop: hears the buttons on its own outbound connection (bot/gateway.py). Works no item.

The connection has its own thread. Pause, Start and Status are done at once, in another; Retry and Drop change an item, so the next tick
does them, in the loop's thread. What a button does is in lib/v1/reports/buttons.py. Only the owner in the bot's `bot.json` may press one.

Each tick also makes the site's channels when they are missing and moves the old ones into the archive (lib/notify.py SiteChannels).
What this stage posts goes to the channel `controls`, also the result of Retry and Drop: they are pressed on an alert, in `needs_you`.

No press is lost without a word. The reply for a press that gets no answer is written down before anything is done (`owed`), becomes the
result once there is one, and is taken out when the press is answered. What is left is posted in `controls` at the next connection or tick:
  pressed while the loop was down     Discord sends the press again, too late to answer it: "the factory was down", and nothing is done
  the loop died while it was at it    the same reply
  down so long that Discord forgot    one line saying from when to when, since nobody knows what was pressed. Not for a gap shorter than the
                                      settings' `back_after_seconds`: Discord itself tells who presses then that it failed
"""

import contextlib
import json
import logging
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from bot import gateway
from bot.core import ConfigError, config_path, escape, load_config
from lib import notify
from lib.v1.control.contracts import soon, span
from lib.v1.reports import buttons, digest

log = logging.getLogger("factory.bot")

when_paused = True  # or nobody could press Start
CONTROLS = (
    "**Factory controls** for {org}\n"
    "Pause: it starts no new work. Start: it works again. Status: what it is doing now.\n"
    "A message about one ticket has its own buttons."
)
MOVED = "The buttons are now in the channel {}."
DISCORD_EPOCH_MS = 1420070400000  # lint: ok an id holds the time it was made
ONLY_THEM = 64  # lint: ok only the one who pressed sees it
LATER = {"type": 5}  # lint: ok "the answer follows"
NOT_YOURS = {"type": 4, "data": {"content": "Only the owner can use these buttons.", "flags": ONLY_THEM}}  # lint: ok
_bots = {}  # org -> Bot


def on_tick(ctx):
    if not notify.bot_ready():  # reports/stages/alerts.py says so when it has something to post
        if ctx.org in _bots:
            _bots.pop(ctx.org).stop()
        return
    if ctx.org not in _bots:
        _bots[ctx.org] = Bot(ctx)
    _bots[ctx.org].tick(ctx)


def back(since, now):
    """Discord never tells which buttons were pressed in the gap. The date is left out when it is today's."""
    today = datetime.fromtimestamp(since).date() == datetime.fromtimestamp(now).date()
    frm, to = (f"<t:{t}:{'t' if today else 'f'}>" for t in (since, now))  # Discord shows it in the reader's own time
    gap = span(max(60, now - since))  # lint: ok at least a minute
    return (
        f"The factory is back. It was off, or not connected to Discord, from {frm} to {to} ({gap}). "
        "If you pressed a button in that time, press it again."
    )


class Bot:
    def __init__(self, ctx):
        self.ctx, self.cfg, self.gateway, self.thread, self.error = ctx, None, None, None, None
        self.memory = gateway.Memory(ctx.home / "v1" / "discord" / f"{ctx.org}.json")
        self.busy, self.posting = set(), threading.Lock()  # busy: presses this process is answering now
        self.worker = ThreadPoolExecutor(1)  # one: Pause then Start must not change places
        self.waiting = deque()  # presses of retry and drop, for the next tick
        self.shown = None  # the text on the message with the controls

    def tick(self, ctx):
        self.ctx = ctx
        while self.waiting:
            self._do(ctx, *self.waiting.popleft())
        cfg = load_config()
        if cfg != self.cfg:  # another token or owner counts from now on
            self.stop()
        if self.thread is None or not self.thread.is_alive():
            error, self.error = self.error, None  # before the new connection, which may end at once with an error of its own
            self._connect(cfg)
            if error:
                raise error  # why the last one ended, once per tick in the loop's log
        channels = self._channels()
        try:
            channels.tidy()
        finally:  # an old channel that cannot be moved holds up nothing
            self._show_controls(channels)
            self.post_owed()

    def stop(self):
        if self.gateway:
            self.gateway.stop()
        self.cfg = self.gateway = self.thread = None

    def _connect(self, cfg):
        if not (cfg.guild and cfg.owner):
            raise ConfigError(
                f"{config_path()} names no Discord server or no owner: run factory-bot setup --replace --guild <id> --owner <id>"
            )
        self.cfg = cfg
        self.gateway = gateway.Gateway(cfg.token, self.memory, self._call, self.connected, self.pressed)
        self.thread = threading.Thread(target=self._listen, args=(self.gateway,), name=f"discord-{self.ctx.org}", daemon=True)
        self.thread.start()

    def _listen(self, connection):
        try:
            connection.run()
        except Exception as e:  # noqa: BLE001 the next tick reports it and connects again
            self.error = e

    def _call(self, method, path, payload=None):
        got = notify.discord_call(method, f"{notify.BOT_API}{path}", payload, token=self.cfg.token)
        return json.loads(got) if got else None

    def _channels(self):
        return notify.SiteChannels(self.cfg.token, self.cfg.guild, self.ctx.org, self.ctx.cfg["discord"])

    def _show_controls(self, channels):
        """One message with the site's buttons, made once and used again after a restart. It also says what the bot is not allowed to do."""
        text, row, at = CONTROLS.format(org=self.ctx.org), buttons.row(self.ctx.org, buttons.SITE), self.memory.get("controls")
        if channels.lacks:
            text += f"\n**{channels.lacks}**"
        if at and at["channel"] not in channels.places("controls"):  # it was in another channel until now
            gone = {"content": MOVED.format(channels.names["controls"]), "components": []}
            with contextlib.suppress(OSError):
                self._call("PATCH", f"/channels/{at['channel']}/messages/{at['message']}", gone)
            at = None
        if at and text == self.shown:
            return
        try:
            if at:
                self._call("PATCH", f"/channels/{at['channel']}/messages/{at['message']}", {"content": text, "components": row})
        except OSError as e:
            if "HTTP 404" not in str(e):
                raise
            at = None  # someone deleted it
        if not at:
            sent = channels.send("controls", text, f"controls {time.time()}", components=row)
            self.memory.update(controls={"channel": sent["channel_id"], "message": sent["id"]})
        self.shown = text
        if channels.lacks:
            log.warning("%s", channels.lacks)

    # ---- called by the connection's thread ----

    def connected(self, down_since):
        now = int(time.time())
        if down_since and now - down_since >= ((self.ctx.cfg["discord"] or {}).get("back_after_seconds") or 0):
            self.memory.owe(f"down-{down_since}", back(down_since, now))
        self._try_post_owed()

    def pressed(self, interaction):
        found = buttons.parse(self.ctx.org, (interaction.get("data") or {}).get("custom_id") or "")
        if not found or interaction.get("guild_id") != str(self.cfg.guild):
            return  # another site's button, or one of the prototype's
        answer = f"/interactions/{interaction['id']}/{interaction['token']}/callback"
        if interaction["member"]["user"]["id"] != str(self.cfg.owner):
            try:
                self._call("POST", answer, NOT_YOURS)
            except OSError as e:
                log.info("a press by someone else got no answer: %s", e)
            return
        name, press_id = buttons.label(*found), interaction["id"]
        at = ((int(press_id) >> 22) + DISCORD_EPOCH_MS) // 1000  # lint: ok Discord's id format
        self.busy.add(press_id)  # before it is owed, or a tick could post the reply now
        self.memory.owe(
            press_id,
            f"The factory did not answer {name}, which you pressed <t:{at}:R>. It was off, or not connected to Discord. If you still want it, press it again.",
        )
        now = found[0] in buttons.SITE
        wait = f"{name}: noted. It will be done {soon(self.ctx.cfg['poll_seconds'])}, and the result then shows in #{self._channels().names['controls']}."
        first = LATER if now else {"type": 4, "data": {"content": wait, "flags": ONLY_THEM}}  # lint: ok "this is the answer"
        try:
            self._call("POST", answer, first)  # Discord takes it for 3 seconds only, so nothing is ever done for an old press
        except OSError as e:
            log.info("a press came too late to answer: %s", e)
            self.busy.discard(press_id)
            self._try_post_owed()
            return
        if now:
            self.worker.submit(self._do, self.ctx, interaction, *found)
        else:
            self.waiting.append((interaction, *found))

    # ---- called by the worker's thread (pause, start, status) and the loop's (retry, drop) ----

    def _do(self, ctx, interaction, name, item):
        try:
            try:
                text = buttons.press(ctx, name, item)
            except Exception as e:  # noqa: BLE001 the owner gets to read it
                log.warning("%s %s failed: %s: %s", name, item, type(e).__name__, e)
                text = f"{buttons.label(name, item)} did not work. Press it again in a minute.\nThe error: {escape(f'{type(e).__name__}: {e}')[: digest.MAX]}"
            self.memory.owe(interaction["id"], text)  # it is done: if the answer cannot be sent, this is what the channel gets
            if item:
                return  # this tick posts it in `controls`: the channel of the alerts holds only what waits for the owner
            path = f"/webhooks/{interaction['application_id']}/{interaction['token']}/messages/@original"
            self._call("PATCH", path, {"content": text, "allowed_mentions": {"parse": []}})
            self.memory.paid(interaction["id"])
        except Exception as e:  # noqa: BLE001 it stays owed
            log.warning("the answer to %s %s was not sent: %s: %s", name, item, type(e).__name__, e)
        finally:
            self.busy.discard(interaction["id"])

    # ---- called by all of them ----

    def post_owed(self):
        """Post the replies nobody has seen yet. A failure raises and leaves the rest for the next time."""
        with self.posting:
            channels = self._channels()
            for what in self.memory.get("owed", {}):
                if what in self.busy:
                    continue
                text = self.memory.get("owed").get(what)  # read now: a moment ago it may have been answered, or got its result
                if text is None:
                    continue
                channels.send("controls", text, f"owed {what}")
                self.memory.paid(what)

    def _try_post_owed(self):
        try:
            self.post_owed()
        except (OSError, ValueError, KeyError) as e:
            log.warning("a reply waits for the next tick: %s: %s", type(e).__name__, e)
