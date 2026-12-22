"""Discord's Gateway with the standard library only: the outbound connection a button press comes in on. The v1 loop runs it in a
thread (lib/v1/reports/stages/bot.py); the loop's Python has no discord.py, which only the bot's own project installs.

What makes a press survive a restart: Discord keeps the events of a lost connection for a few minutes and sends them again to the
session that resumes. The session, and the number of the last event that was dealt with, are in a file (`Memory`), so the next process
resumes the session of the one that died. When Discord no longer has the session, `on_connect` gets the time the bot was last connected.
"""

import base64
import contextlib
import hashlib
import json
import logging
import os
import random
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

from bot.core import read_json, write_json_600

log = logging.getLogger("factory-bot.gateway")
TIMEOUT = 10  # to connect, and for one send
FIRST_WAIT, LONGEST_WAIT = 1, 60  # seconds between two tries to connect: doubled each time
A_LOOK = 0.01  # to read what is there already
STEADY = 60  # a connection that lasted this long was a good one: the next wait is the first again
BIGGEST = 1 << 24  # bytes in one message
MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455
CONTINUED, TEXT, BINARY, CLOSE, PING, PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
DISPATCH, HEARTBEAT, IDENTIFY, RESUME, RECONNECT, INVALID_SESSION, HELLO, HEARTBEAT_ACK = 0, 1, 2, 6, 7, 9, 10, 11
REFUSED = {4004: "the token is wrong", 4010: "bad shard", 4011: "too many servers", 4012: "old API", 4013: "bad intents", 4014: "intents"}
SESSION_OVER = (4007, 4009)
NO_INTENTS = 0  # button presses come without any
STYLES = {"blue": 1, "grey": 2, "green": 3, "red": 4}


class Refused(Exception):
    """Discord will not take this bot; trying again does not help."""


class Dropped(Exception):
    """This connection is over; connect again."""


def button_row(buttons):
    """The `components` of a message with one row of buttons: [(label, custom_id, colour)]."""
    return [{"type": 1, "components": [{"type": 2, "style": STYLES[c], "label": label, "custom_id": cid} for label, cid, c in buttons]}]


class Memory:
    """A small JSON file (mode 600): the session, and `owed`, the replies that must still be posted. Used by several threads."""

    def __init__(self, path):
        self.path, self._lock = path, threading.RLock()
        kept = read_json(path)
        self._data = kept if isinstance(kept, dict) else {}

    def get(self, key, default=None):
        with self._lock:
            return self._data.get(key, default)

    def update(self, **values):
        """None takes a key out."""
        with self._lock:
            data = {k: v for k, v in {**self._data, **values}.items() if v is not None}
            write_json_600(self.path, data)
            self._data = data

    def owe(self, key, text):
        with self._lock:
            self.update(owed={**self.get("owed", {}), key: text})

    def paid(self, key):
        with self._lock:
            self.update(owed={k: v for k, v in self.get("owed", {}).items() if k != key})


class WebSocket:
    """The client side of RFC 6455, as far as Discord uses it."""

    def __init__(self, url):
        u = urlsplit(url)
        if u.scheme != "wss" and u.hostname != "127.0.0.1":  # the token goes over it
            raise ValueError("the gateway address is not wss://")
        self.buf, self.parts = bytearray(), b""
        self.sock = socket.create_connection((u.hostname, u.port or 443), TIMEOUT)
        try:
            if u.scheme == "wss":
                self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=u.hostname)
            self._shake_hands(u)
        except BaseException:
            self.close()
            raise

    def _shake_hands(self, u):
        key = base64.b64encode(os.urandom(16)).decode()
        lines = (
            f"GET {u.path or '/'}?v=10&encoding=json HTTP/1.1",
            f"Host: {u.netloc}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        )
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buf:
            self._read()
            if len(self.buf) > BIGGEST:
                raise Dropped("no end to the handshake")
        head, _, rest = bytes(self.buf).partition(b"\r\n\r\n")
        self.buf = bytearray(rest)
        status, *headers = head.decode("latin-1").split("\r\n")
        got = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in headers)}
        want = base64.b64encode(hashlib.sha1((key + MAGIC).encode()).digest()).decode()
        if status.split(" ")[1:2] != ["101"] or got.get("sec-websocket-accept") != want:
            raise Dropped(f"no websocket: {status[:60]}")

    def _read(self):
        data = self.sock.recv(65536)
        if not data:
            raise Dropped("closed by the other side")
        self.buf += data

    def _frame(self):
        """(is it the last part, opcode, data) of the first whole frame in the buffer, or None."""
        b = self.buf
        if len(b) < 2:
            return None
        n = b[1] & 0x7F
        at = {126: 4, 127: 10}.get(n, 2)
        if len(b) < at:
            return None
        if at > 2:
            n = int.from_bytes(b[2:at], "big")
        if n > BIGGEST:
            raise Dropped("a message that is too big")
        if len(b) < at + n:
            return None
        found = bool(b[0] & 0x80), b[0] & 0x0F, bytes(b[at : at + n])
        del b[: at + n]
        return found

    def receive(self, seconds):
        """The next message, or None when none came in this time."""
        end = time.monotonic() + seconds
        while True:
            frame = self._frame()
            if frame is None:
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.sock.settimeout(left)
                try:
                    self._read()
                except TimeoutError:
                    return None
                continue
            last, op, data = frame
            if op == PING:
                self._send(PONG, data)
            elif op == CLOSE:
                self._closed(int.from_bytes(data[:2], "big"))
            elif op in (CONTINUED, TEXT, BINARY):
                self.parts += data
                if len(self.parts) > BIGGEST:
                    raise Dropped("a message that is too big")
                if last:
                    whole, self.parts = self.parts, b""
                    return json.loads(whole)

    @staticmethod
    def _closed(code):
        if code in REFUSED:
            raise Refused(f"Discord refused the bot: {REFUSED[code]} (close code {code})")
        e = Dropped(f"close code {code}")
        e.session_over = code in SESSION_OVER
        raise e

    def send(self, message):
        self._send(TEXT, json.dumps(message).encode())

    def _send(self, op, data):
        n, mask = len(data), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + n.to_bytes(2, "big")  # nothing sent here is over 64 kB
        self.sock.settimeout(TIMEOUT)
        self.sock.sendall(bytes([0x80 | op]) + size + mask + bytes(x ^ mask[i % 4] for i, x in enumerate(data)))

    def close(self):
        """No close frame: after one, Discord would end the session, and it could not be resumed."""
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes a thread that is reading
        self.sock.close()


class Gateway:
    """One bot connection, for ever. `call(method, path)` asks Discord's HTTP API.

    on_connect(down_since)   connected. down_since: None, or when the last session ended (epoch s) if Discord no longer has it, so
                             nobody knows which buttons were pressed since
    on_press(interaction)    a button press, new or kept by Discord. It must return soon; an error means it comes again
    """

    def __init__(self, token, memory, call, on_connect, on_press):
        self.token, self.memory, self.call, self.on_connect, self.on_press = token, memory, call, on_connect, on_press
        self.stopped, self.ws, self.up = threading.Event(), None, False

    def run(self):
        """Returns when `stopped` is set. Raises Refused."""
        wait = FIRST_WAIT
        while not self.stopped.is_set():
            began = time.monotonic()
            try:
                self._session()
            except Refused:
                raise
            except Exception as e:  # noqa: BLE001 whatever broke, a new connection is the way out
                log.info("connection ended: %s: %s", type(e).__name__, e if isinstance(e, Dropped) else "")
                if getattr(e, "session_over", False):
                    self._forget()
            if time.monotonic() - began >= STEADY:
                wait = FIRST_WAIT
            self.stopped.wait(wait)
            wait = min(wait * 2, LONGEST_WAIT)

    def stop(self):
        self.stopped.set()
        if self.ws:
            self.ws.close()

    def _forget(self):
        self.memory.update(session=None, resume_url=None, seq=None)

    def _find(self):
        """The address for a new session."""
        got = self.call("GET", "/gateway/bot")
        if got["session_start_limit"]["remaining"] < 1:  # one more and Discord resets the token
            raise Dropped("no new sessions left today")
        return got["url"]

    def _session(self):
        self.up = False
        session, url = self.memory.get("session"), self.memory.get("resume_url")
        try:
            self.ws = WebSocket(url if session and url else self._find())
        except (OSError, Dropped):
            self.memory.update(resume_url=None)  # that server may be gone; the session can also be resumed at the usual address
            raise
        try:
            hello = self.ws.receive(TIMEOUT)
            if not hello or hello["op"] != HELLO:
                raise Dropped("no hello")
            if session:
                self.ws.send({"op": RESUME, "d": {"token": self.token, "session_id": session, "seq": self.memory.get("seq")}})
            else:
                about = {"os": "macos", "browser": "agent-factory", "device": "agent-factory"}
                self.ws.send({"op": IDENTIFY, "d": {"token": self.token, "intents": NO_INTENTS, "properties": about}})
            self._listen(hello["d"]["heartbeat_interval"] / 1000)
        finally:
            self.ws.close()

    def _listen(self, every):
        beat, answered = time.monotonic() + every * random.random(), True
        while not self.stopped.is_set():
            message = self.ws.receive(max(beat - time.monotonic(), A_LOOK))
            if time.monotonic() >= beat and (answered or message is None):  # a message first: it may be the answer
                if not answered:
                    raise Dropped("the last heartbeat got no answer")
                self._beat()
                beat, answered = time.monotonic() + every, False
            if message is None:
                continue
            op = message["op"]
            if op == DISPATCH:
                self._event(message)
            elif op == HEARTBEAT:
                self._beat()
            elif op == HEARTBEAT_ACK:
                answered = True
                if self.up:  # before that, `alive` still says when the last connection ended
                    self.memory.update(alive=int(time.time()))
            elif op == RECONNECT:
                raise Dropped("asked to connect again")
            elif op == INVALID_SESSION:
                if not message["d"]:
                    self._forget()
                raise Dropped("no such session")

    def _beat(self):
        self.ws.send({"op": HEARTBEAT, "d": self.memory.get("seq")})

    def _event(self, message):
        """The event first, then its number: a kill in between brings the event again."""
        kind, data, keep = message["t"], message["d"], {}
        if kind == "READY":
            self.on_connect(self.memory.get("alive"))
            keep = {"session": data["session_id"], "resume_url": data["resume_gateway_url"]}
        elif kind == "RESUMED":
            self.on_connect(None)
        elif kind == "INTERACTION_CREATE":
            self.on_press(data)
        self.memory.update(seq=message["s"], alive=int(time.time()), **keep)
        self.up = self.up or kind in ("READY", "RESUMED")
