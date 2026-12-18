"""Item 29: the bot with a fake Discord. No network, no token on screen."""

import json
import logging
import os

import pytest
from conftest import GUILD, OWNER, TOKEN, run

import cli
import core

AREA_CH_NAME = "my-area"


def mode(p):
    return oct(p.stat().st_mode & 0o777)


def tick(cfg, api, memo=None):
    run(core.tick(cfg, api, {} if memo is None else memo))


def set_up(cfg, api, area, memo=None):
    core.add_area(area)
    tick(cfg, api, memo)
    return core.area_cfg(area)


def test_add_makes_category_channel_and_board_once(cfg, api, area):
    memo = {}
    ac = set_up(cfg, api, area, memo)
    assert [m[0] for m in api.made if m[0] != "message"] == ["category", "channel"]
    assert ("channel", AREA_CH_NAME) in api.made and ("category", "factory") in api.made
    assert ac["guild"] == GUILD and ac["board"] in api.pinned and ac["board"] in api.messages
    assert mode(area / ".factory" / "discord.json") == "0o600"
    before = list(api.made)
    tick(cfg, api, memo)
    tick(cfg, api, memo)  # a rerun makes nothing new
    assert api.made == before and len(api.pinned) == 1
    assert core.add_area(area) is False and json.loads((core.bot_home() / "areas.json").read_text()) == [str(area.resolve())]


def test_failed_pin_never_posts_a_second_board(cfg, api, area):
    """Live bug 2026-12-18: the pin failed (no Pin Messages permission) and every pass posted a new board (81)."""

    async def no_pin(channel, message):
        raise PermissionError("Missing Permissions")

    api.pin = no_pin
    core.add_area(area)
    memo = {}
    for _ in range(5):
        tick(cfg, api, memo)
    boards = [m for m in api.made if m[0] == "message"]
    assert len(boards) == 1, boards
    assert json.loads((area / ".factory" / "discord.json").read_text())["board"] == boards[0][1]


def test_required_permissions_are_a_subset_of_the_invite():
    assert core.REQUIRED & core.PERMISSIONS == core.REQUIRED and core.PERMISSIONS & core.PIN_MESSAGES


def test_second_area_shares_the_category(cfg, api, area, tmp_path):
    other = tmp_path / "other"
    (other / ".factory").mkdir(parents=True)
    (other / ".factory" / "id").write_text("x")
    set_up(cfg, api, area)
    set_up(cfg, api, other)
    assert [m for m in api.made if m[0] == "category"] == [("category", "factory")]
    assert ("channel", "other") in api.made


def test_board_is_edited_not_reposted(cfg, api, area):
    memo = {}
    ac = set_up(cfg, api, area, memo)
    assert "b-vague" in api.messages[ac["board"]]["text"]
    (area / ".factory" / "items" / "b-vague" / "journal.json").write_text(json.dumps({"item": "b-vague", "state": "done"}))
    tick(cfg, api, memo)
    assert "b-vague (unclear)" not in api.messages[ac["board"]]["text"] and len(api.pinned) == 1


def test_deleted_board_is_posted_and_pinned_again(cfg, api, area):
    memo = {}
    ac = set_up(cfg, api, area, memo)
    del api.messages[ac["board"]]
    memo.clear()
    tick(cfg, api, memo)
    new = core.area_cfg(area)["board"]
    assert new != ac["board"] and new in api.messages and api.pinned[-1] == new


def test_outbox_posted_and_archived(cfg, api, area):
    ac = set_up(cfg, api, area)
    box = area / ".factory" / "outbox"
    box.mkdir()
    (box / "20261218T010101Z.json").write_text(json.dumps({"text": "my-area: b-vague held (unclear). Next: x"}))
    (box / "20261218T010102Z.json").write_text("not json")
    tick(cfg, api, {})
    posted = [m for m in api.messages.values() if m["channel"] == ac["channel"] and m["text"].startswith("my-area:")]
    assert len(posted) == 1 and posted[0]["mention"] is None and posted[0]["view"] is None
    assert [p.name for p in (box / "sent").iterdir()] == ["20261218T010101Z.json"]
    assert [p.name for p in (box / "bad").iterdir()] == ["20261218T010102Z.json"]
    assert list(box.glob("*.json")) == []
    tick(cfg, api, {})
    assert len([m for m in api.messages.values() if m["text"].startswith("my-area:")]) == 1


def write_ask(ask):
    d = core.bot_home() / "asks"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{ask['id']}.json").write_text(json.dumps(ask))
    return d


def tap(cid, author=OWNER, channel=None, values=(), tid=900, parent=None):
    return core.Tap(tid, author, GUILD, channel, parent, cid, values)


def test_ask_has_mention_and_buttons_in_area_channel(cfg, api, area):
    ac = set_up(cfg, api, area)
    d = write_ask({"id": "a1", "text": "Proceed?", "kind": "yes-no", "area": str(area)})
    tick(cfg, api, {})
    posted = json.loads((d / "a1.posted").read_text())
    m = api.messages[posted["message"]]
    assert posted["channel"] == ac["channel"] and m["mention"] == OWNER and f"<@{OWNER}> Proceed?" in m["text"]
    assert [i[1] for i in m["view"]["items"]] == ["fa:a1:0", "fa:a1:1"] and not m["view"]["disabled"]
    n = len(api.messages)
    tick(cfg, api, {})
    assert len(api.messages) == n  # posted once


def test_ask_without_area_goes_to_factory_channel(cfg, api, area):
    d = write_ask({"id": "lead1", "text": "Which?", "kind": "choice", "options": ["red", "blue", "green"]})
    tick(cfg, api, {})
    posted = json.loads((d / "lead1.posted").read_text())
    assert ("channel", "factory") in api.made and api.channels[(api.categories["factory"], "factory")] == posted["channel"]
    assert len(api.messages[posted["message"]]["view"]["items"]) == 3


def test_owner_tap_writes_answer_600_and_disables_buttons(cfg, api, area):
    set_up(cfg, api, area)
    d = write_ask({"id": "a1", "text": "Which?", "kind": "choice", "options": ["red", "blue"], "area": str(area)})
    tick(cfg, api, {})
    ch = json.loads((d / "a1.posted").read_text())["channel"]
    assert run(core.handle_tap(cfg, tap("fa:a1:1", channel=ch), api)) == "saved"
    f = d / "a1.answer.json"
    ans = json.loads(f.read_text())
    assert mode(f) == "0o600" and ans["id"] == "a1" and ans["choice"] == "blue" and ans["user"] == OWNER and ans["at"].endswith("Z")
    text, view = api.shown[0]
    assert view["disabled"] and "Answered: **blue**" in text
    assert run(core.handle_tap(cfg, tap("fa:a1:0", channel=ch, tid=901), api)) == "duplicate"
    assert json.loads(f.read_text())["choice"] == "blue"


def test_other_users_tap_refused(cfg, api, area):
    set_up(cfg, api, area)
    d = write_ask({"id": "a1", "text": "Proceed?", "kind": "yes-no", "area": str(area)})
    tick(cfg, api, {})
    ch = json.loads((d / "a1.posted").read_text())["channel"]
    assert run(core.handle_tap(cfg, tap("fa:a1:0", author=7, channel=ch), api)) == "refused"
    assert api.eph == ["Only the owner can answer."] and not (d / "a1.answer.json").exists() and api.shown == []


def test_approve_like_option_is_plain_text_without_buttons(cfg, api, area):
    set_up(cfg, api, area)
    for n, opt in enumerate(["Approve", "merge it", "Drop", "run now", "Ship it", "go ahead"]):
        d = write_ask({"id": f"x{n}", "text": "What now?", "kind": "choice", "options": ["fine", opt], "area": str(area)})
        tick(cfg, api, {})
        posted = json.loads((d / f"x{n}.posted").read_text())
        m = api.messages[posted["message"]]
        assert m["view"] is None and "No buttons" in m["text"]
        assert run(core.handle_tap(cfg, tap(f"fa:x{n}:0", channel=posted["channel"]), api)) == "ignored"
        assert not (d / f"x{n}.answer.json").exists()


def test_bad_ask_gets_an_error_marker_not_a_post(cfg, api, area):
    d = write_ask({"id": "bad", "text": "x", "kind": "weird"})
    n = len(api.messages)
    tick(cfg, api, {})
    assert (d / "bad.error").exists() and len(api.messages) == n


def test_tap_in_wrong_channel_or_guild_ignored(cfg, api, area):
    set_up(cfg, api, area)
    write_ask({"id": "a1", "text": "Proceed?", "kind": "yes-no", "area": str(area)})
    tick(cfg, api, {})
    assert run(core.handle_tap(cfg, tap("fa:a1:0", channel=12345), api)) == "ignored"
    assert run(core.handle_tap(cfg, core.Tap(1, OWNER, 55, 1, None, "fa:a1:0"), api)) == "ignored"


# ---- held items: threads, questions, replies (from the prototype, per area channel) ----


def qjson(area, qs):
    (area / ".factory" / "items" / "b-vague" / "questions.json").write_text(json.dumps({"questions": qs}))


GOOD = [
    {"id": "ok", "text": "Proceed?", "kind": "yes-no"},
    {"id": "which", "text": "Which?", "kind": "choice", "options": ["a", "b", "c"]},
    {"id": "why", "text": "Why? @everyone", "kind": "open"},
]


def thread_setup(cfg, api, area):
    ac = set_up(cfg, api, area)
    (t,) = api.threads
    return ac, t


def answers(area):
    return sorted((area / ".factory" / "answers").rglob("*.md"))


def test_held_item_gets_one_thread_in_the_area_channel(cfg, api, area):
    qjson(area, GOOD)
    ac, t = thread_setup(cfg, api, area)
    assert t["channel"] == ac["channel"] and t["name"] == "b-vague" and "@\u200beveryone" in t["text"]
    assert [q[1]["items"][0][1] for q in t["questions"]] == ["b-vague:ok:0", "b-vague:which:0"]
    tick(cfg, api, {})
    assert len(api.threads) == 1


def msg(t, text, author=OWNER, mid=500, ac=None):
    return core.Msg(mid, author, False, GUILD, t["id"], t["channel"], text)


def test_owner_reply_saved_and_others_ignored(cfg, api, area):
    _, t = thread_setup(cfg, api, area)
    assert run(core.handle(cfg, msg(t, "Use README.md"), api)) == "saved"
    (f,) = answers(area)
    assert f.parent.name == "b-vague" and "Use README.md" in f.read_text() and api.reacted == [500]
    assert run(core.handle(cfg, msg(t, "hi", author=7, mid=501), api)) == "ignored"
    assert run(core.handle(cfg, core.Msg(502, OWNER, False, GUILD, 4242, t["channel"], "x"), api)) == "ignored"
    assert len(answers(area)) == 1


def test_approve_reply_gets_fixed_answer(cfg, api, area):
    _, t = thread_setup(cfg, api, area)
    assert run(core.handle(cfg, msg(t, "approve"), api)) == "approval"
    assert api.said[-1].startswith("Approvals are done on your machine") and answers(area) == []


def test_item_tap_owner_saved_other_refused(cfg, api, area):
    qjson(area, GOOD)
    _, t = thread_setup(cfg, api, area)
    other = core.Tap(1, 7, GUILD, t["id"], t["channel"], "b-vague:ok:0")
    assert run(core.handle_tap(cfg, other, api)) == "refused" and api.eph == ["Only the owner can answer."]
    mine = core.Tap(2, OWNER, GUILD, t["id"], t["channel"], "b-vague:ok:0")
    assert run(core.handle_tap(cfg, mine, api)) == "saved"
    (f,) = answers(area)
    assert mode(f) == "0o600" and f.read_text().endswith("---\nYes\n") and api.shown[0][1]["disabled"]


def test_bad_item_question_options_become_open(area):
    qjson(area, [{"id": "c", "text": "y", "kind": "choice", "options": ["fine", "approve"]}])
    assert [q["kind"] for q in core.questions(area, "b-vague")] == ["open"]


# ---- setup, import, add: no secret on screen ----


def test_import_copies_token_without_printing_it(home, tmp_path, capsys, monkeypatch):
    other = tmp_path / "other-home"
    monkeypatch.setenv("FACTORY_BOT_HOME", str(other))
    old = tmp_path / "discord-bot.json"
    old.write_text(json.dumps({"token": TOKEN, "guild": 11, "channel": 22, "owner": 33}))
    old.chmod(0o600)
    assert cli.main(["import", str(old)]) == 0
    out = capsys.readouterr()
    assert TOKEN not in out.out and TOKEN not in out.err and "left in place" in out.out
    d = json.loads((other / "bot.json").read_text())
    assert d == {"token": TOKEN, "guild": 11, "owner": 33} and mode(other / "bot.json") == "0o600" and old.exists()
    assert cli.main(["import", str(old)]) == 1  # not overwritten without --replace
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err


def test_import_bad_file_names_no_secret(home, tmp_path, capsys):
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"tokn": TOKEN}))
    assert cli.main(["import", str(old), "--replace"]) == 1
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err


def test_setup_without_terminal_prints_the_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FACTORY_BOT_HOME", str(tmp_path / "h"))
    assert cli.main(["setup", "--guild", "5", "--owner", "6"]) == 1
    assert "factory-bot setup --guild 5 --owner 6" in capsys.readouterr().err


def test_setup_hidden_prompt_writes_600(tmp_path, monkeypatch, capsys):
    h = tmp_path / "h"
    monkeypatch.setenv("FACTORY_BOT_HOME", str(h))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("getpass.getpass", lambda prompt: TOKEN + "\n")
    monkeypatch.setattr(cli, "app_id", lambda token: (42, ""))
    assert cli.main(["setup", "--guild", "5", "--owner", "6"]) == 0
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err
    steps = [ln[:2] for ln in out.out.splitlines() if ln[:1].isdigit()]
    assert steps == ["1.", "2.", "3.", "4.", "5.", "7."] and "client_id=42" in out.out
    assert json.loads((h / "bot.json").read_text()) == {"token": TOKEN, "guild": 5, "owner": 6} and mode(h / "bot.json") == "0o600"


def test_add_registers_once(home, area, capsys):
    assert cli.main(["add", str(area)]) == 0 and cli.main(["add", str(area)]) == 0
    assert capsys.readouterr().out.count("already registered") == 1
    assert cli.main(["add", str(area.parent)]) == 1


def test_invite_permissions():
    url = cli.invite_url(42)
    assert "client_id=42" in url and "scope=bot%20applications.commands" in url and f"permissions={309237722128 | (1 << 51)}&" in url
    perms = int(url.split("permissions=")[1].split("&")[0])
    for name, bit in {
        "view": 10,
        "send": 11,
        "manage_channels": 4,
        "threads": 35,
        "in_threads": 38,
        "history": 16,
        "pin": 13,
    }.items():
        assert perms >> bit & 1, name


def test_token_never_in_logs_or_repr(cfg, api, area, caplog):
    caplog.set_level(logging.DEBUG)
    set_up(cfg, api, area)
    assert TOKEN not in caplog.text and TOKEN not in repr(cfg)


def test_config_must_be_mode_600(home):
    core.config_path().chmod(0o644)
    with pytest.raises(core.ConfigError) as e:
        core.load_config()
    assert TOKEN not in str(e.value)
    os.chmod(core.config_path(), 0o600)


def test_guild_and_owner_found_when_not_given(home):
    core.save_config(TOKEN, None, None)
    cfg = core.load_config()
    assert cfg.guild is None and cfg.owner is None and json.loads(core.config_path().read_text()) == {"token": TOKEN}
    assert core.resolve_config(cfg, []) == (cfg, "none")  # joined none: wait
    assert core.resolve_config(cfg, [(5, 6), (7, 8)]) == (cfg, "many")  # more than one: refuse
    found, why = core.resolve_config(cfg, [(5, 6)])
    assert why == "ok" and (found.guild, found.owner) == (5, 6)
    assert json.loads(core.config_path().read_text()) == {"token": TOKEN, "guild": 5, "owner": 6}  # saved on first run
    assert mode(core.config_path()) == "0o600" and core.load_config() == found


def test_given_owner_wins_and_given_guild_needs_no_search(home):
    core.save_config(TOKEN, None, 99)
    found, why = core.resolve_config(core.load_config(), [(5, 6)])
    assert why == "ok" and (found.guild, found.owner) == (5, 99)
    core.save_config(TOKEN, 5, None)
    assert core.resolve_config(core.load_config(), [(5, 6), (7, 8)])[0].owner == 6  # a set guild is not "many"
    core.save_config(TOKEN, 5, 3)
    assert core.resolve_config(core.load_config(), [])[1] == "ok"


def test_bot_runs_on_resolved_ids(home, api, area):
    core.save_config(TOKEN, None, None)
    cfg, _ = core.resolve_config(core.load_config(), [(GUILD, OWNER)])
    set_up(cfg, api, area)
    assert core.area_cfg(area)["guild"] == GUILD


def test_setup_without_guild_or_owner(tmp_path, monkeypatch, capsys):
    h = tmp_path / "h"
    monkeypatch.setenv("FACTORY_BOT_HOME", str(h))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("getpass.getpass", lambda prompt: TOKEN)
    monkeypatch.setattr(cli, "app_id", lambda token: (None, "could not ask Discord (test)"))
    assert cli.main(["setup"]) == 0
    assert json.loads((h / "bot.json").read_text()) == {"token": TOKEN} and TOKEN not in "".join(capsys.readouterr())


# ---- bot home discovery, channel reuse ----


def test_bot_home_nearest_factory_bot_folder_above_the_area(tmp_path, monkeypatch):
    n = core.lib("notify")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FACTORY_BOT_HOME", str(tmp_path / "envhome"))
    acct = tmp_path / "home" / "Projects" / "acct"
    area = acct / "repo" / "sub"
    area.mkdir(parents=True)
    assert n.bot_home(area) == tmp_path / "envhome"  # none above: the env
    assert n.bot_home() == tmp_path / "envhome"
    (tmp_path / "home" / ".factory-bot").mkdir()  # in $HOME itself: not used
    assert n.bot_home(area) == tmp_path / "envhome"
    (acct / ".factory-bot").mkdir()
    assert n.bot_home(area) == acct / ".factory-bot"
    (acct / "repo" / ".factory-bot").mkdir()  # the nearest wins
    assert n.bot_home(area) == acct / "repo" / ".factory-bot"
    monkeypatch.delenv("FACTORY_BOT_HOME")
    monkeypatch.delenv("AGENT_FACTORY_HOME", raising=False)
    assert n.bot_home(tmp_path / "elsewhere") == tmp_path / "home" / ".agent-factory" / "bot"  # the default


def test_add_uses_the_same_home_as_site_new(tmp_path, monkeypatch, capsys):
    n = core.lib("notify")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("FACTORY_BOT_HOME", raising=False)
    acct = tmp_path / "home" / "acct"
    area = acct / "proj"
    (area / ".factory").mkdir(parents=True)
    (area / ".factory" / "id").write_text("x")
    (acct / ".factory-bot").mkdir()
    assert cli.main(["add", str(area)]) == 0
    assert json.loads((acct / ".factory-bot" / "areas.json").read_text()) == [str(area.resolve())]
    assert n.bot_areas(area) == [str(area.resolve())] and n.bot_area(area / ".factory")
    assert n.bot_add(area) is False


def test_existing_channel_is_reused_never_duplicated(cfg, api, area):
    api.channels[(1, "My_Area")] = 777  # made by hand, other case and a different category
    ac = set_up(cfg, api, area)
    assert ac["channel"] == 777 and ("channel", "my-area") not in api.made
    other = area.parent / "Fo o-bar"
    (other / ".factory").mkdir(parents=True)
    (other / ".factory" / "id").write_text("x")
    api.channels[(2, "foo bar")] = 888
    assert set_up(cfg, api, other)["channel"] == 888
