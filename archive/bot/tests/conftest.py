"""A fake Discord: records what the bot asks of it. No network."""

import asyncio
import itertools
import json

import pytest

import core

GUILD, OWNER, TOKEN = 1, 3, "SECRET-TOKEN-xyz.123"


class FakeApi:
    def __init__(self):
        self.ids = itertools.count(100)
        self.categories, self.channels, self.messages = {}, {}, {}  # name -> id; (category, name) -> id; id -> dict
        self.pinned, self.threads, self.said, self.reacted, self.eph, self.shown = [], [], [], [], [], []
        self.made = []  # every create call, in order

    async def ensure_category(self, guild, name):
        if name not in self.categories:
            self.categories[name] = next(self.ids)
            self.made.append(("category", name))
        return self.categories[name]

    async def text_channels(self, guild):
        return [(cid, name) for (cat, name), cid in self.channels.items()]

    async def create_channel(self, guild, category, name):
        self.channels[(category, name)] = cid = next(self.ids)
        self.made.append(("channel", name))
        return cid

    async def send(self, channel, text, mention=None, view=None):
        mid = next(self.ids)
        self.messages[mid] = {"channel": channel, "text": text, "mention": mention, "view": view}
        self.made.append(("message", mid))
        return mid

    async def pin(self, channel, message):
        self.pinned.append(message)

    async def edit(self, channel, message, text):
        if message not in self.messages:
            return False
        self.messages[message]["text"] = text
        return True

    async def create_thread(self, channel, name, text):
        tid = next(self.ids)
        self.threads.append({"id": tid, "channel": channel, "name": name, "text": text, "questions": []})
        return tid

    async def post(self, thread, text):
        self.said.append(text)

    async def post_question(self, thread, text, view):
        next(t for t in self.threads if t["id"] == thread)["questions"].append((text, view))

    async def ephemeral(self, tap, text):
        self.eph.append(text)

    async def show_choice(self, tap, text, view):
        self.shown.append((text, view))

    async def say(self, msg, text):
        self.said.append(text)

    async def react(self, msg):
        self.reacted.append(msg.id)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "bothome"
    monkeypatch.setenv("FACTORY_BOT_HOME", str(h))
    core.save_config(TOKEN, GUILD, OWNER)
    return h


@pytest.fixture
def area(tmp_path):
    f = tmp_path / "My Area" / ".factory"
    (f / "items" / "b-vague" / "runs").mkdir(parents=True)
    (f / "id").write_text("test-id")
    (f / "items" / "b-vague" / "journal.json").write_text(json.dumps({"item": "b-vague", "state": "held", "held_reason": "unclear"}))
    return f.parent


@pytest.fixture
def cfg(home):
    return core.load_config()


@pytest.fixture
def api():
    return FakeApi()
