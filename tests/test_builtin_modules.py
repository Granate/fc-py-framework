"""Tests for the modules that ship in Modules/."""
import queue

import pytest

import bot
from bot import Dispatcher, Message
from conftest import drain


def run_handler(module, msg):
    q = queue.Queue()
    q.put(msg)
    module.handler(q)


def pm(text, sender="Moo"):
    return Message(code="PRI", json={"character": sender, "message": text})


def chat(text, channel="ADH-123", sender="Moo"):
    return Message(code="MSG", json={"channel": channel, "character": sender, "message": text})


def test_all_shipped_modules_load(loaded_modules):
    for name in ["pin_responder", "help_command", "simple_echo_command", "print_to_console", "chat_write_to_logfile", "owner_commands", "login_to_room", "moderation_commands", "automod", "age_check"]:
        assert name in loaded_modules


# ---------------------------------------------------------------- pin_responder

def test_pin_responder_answers_pings(loaded_modules, out_q):
    pin = loaded_modules["pin_responder"]
    assert pin.predicate(Message(raw="PIN"))
    assert not pin.predicate(chat("PIN"))

    run_handler(pin, Message(raw="PIN"))
    assert [str(m) for m in drain(out_q)] == ["PIN {}"]


# ---------------------------------------------------------------- !echo

def test_echo_predicate(loaded_modules):
    echo = loaded_modules["simple_echo_command"]
    assert echo.predicate(pm("!echo hi"))
    assert echo.predicate(pm("!echo"))
    assert not echo.predicate(pm("!echoes"))
    assert not echo.predicate(chat("!echo hi"))  # PMs only


def test_echo_repeats_text(loaded_modules, out_q):
    run_handler(loaded_modules["simple_echo_command"], pm("!echo hello world"))
    [reply] = drain(out_q)
    assert reply.code == "PRI"
    assert reply.json["recipient"] == "Moo"
    assert '"hello world"' in reply.json["message"]


def test_echo_with_no_text_explains_usage(loaded_modules, out_q):
    run_handler(loaded_modules["simple_echo_command"], pm("!echo"))
    [reply] = drain(out_q)
    assert "Command usage" in reply.json["message"]


# ---------------------------------------------------------------- !help

@pytest.fixture
def dispatcher_with_commands(loaded_modules, monkeypatch):
    d = Dispatcher()
    d.replace_modules(loaded_modules.values())  # same path the bot uses at startup
    monkeypatch.setattr(bot, "dispatcher", d, raising=False)
    return d


def test_help_lists_commands_in_pm(loaded_modules, dispatcher_with_commands, out_q):
    run_handler(loaded_modules["help_command"], pm("!help"))
    [reply] = drain(out_q)
    assert reply.code == "PRI"
    assert reply.json["recipient"] == "Moo"
    assert "!echo" in reply.json["message"]
    assert "!help" in reply.json["message"]


def test_help_replies_in_channel(loaded_modules, dispatcher_with_commands, out_q):
    help_cmd = loaded_modules["help_command"]
    assert help_cmd.predicate(chat("!help"))

    run_handler(help_cmd, chat("!help", channel="ADH-999"))
    [reply] = drain(out_q)
    assert reply.code == "MSG"
    assert reply.json["channel"] == "ADH-999"


def test_help_hides_owner_commands_from_everyone_else(loaded_modules, dispatcher_with_commands, out_q, monkeypatch):
    monkeypatch.setattr(bot, "owners", ["Owner"])
    run_handler(loaded_modules["help_command"], pm("!help", sender="Random Person"))
    [reply] = drain(out_q)
    assert "Owner only" not in reply.json["message"]
    assert "!reload" not in reply.json["message"]


def test_help_shows_owner_commands_to_owners(loaded_modules, dispatcher_with_commands, out_q, monkeypatch):
    monkeypatch.setattr(bot, "owners", ["Owner"])
    run_handler(loaded_modules["help_command"], pm("!help", sender="Owner"))
    [reply] = drain(out_q)
    assert "Currently loaded commands: [ !help, !echo ]" in reply.json["message"]
    assert "Owner only: [ !agecheck, !kick, !timeout, !desc, !status, !reload ]" in reply.json["message"]


# ---------------------------------------------------------------- logging modules

def test_chat_logger_writes_channel_and_pm_logs(loaded_modules, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    logger = loaded_modules["chat_write_to_logfile"]

    run_handler(logger, chat("hello room", channel="ADH-123"))
    run_handler(logger, pm("hello bot", sender="Moo"))

    assert "Moo: hello room" in (tmp_path / "logs" / "ADH-123.log").read_text(encoding="utf-8")
    assert "Moo: hello bot" in (tmp_path / "logs" / "Moo.log").read_text(encoding="utf-8")


def test_console_printer_ignores_noisy_codes(loaded_modules):
    printer = loaded_modules["print_to_console"]
    assert printer.predicate(chat("hi"))
    assert not printer.predicate(Message(code="NLN", json={}))


# ---------------------------------------------------------------- login_to_room

@pytest.mark.parametrize("rooms", [["ADH-1"], ["ADH-1", "ADH-2"]])
def test_login_to_room_joins_rooms_and_sets_status(loaded_modules, out_q, monkeypatch, rooms):
    room = loaded_modules["login_to_room"]
    monkeypatch.setattr(bot, "botname", "Test Bot")
    monkeypatch.setattr(bot, "room_codes", rooms)

    assert room.predicate(Message(code="IDN", json={"character": "Test Bot"}))
    run_handler(room, Message(code="IDN", json={"character": "Test Bot"}))

    *joins, sta = drain(out_q)
    assert [(m.code, m.json["channel"]) for m in joins] == [("JCH", r) for r in rooms]
    assert sta.code == "STA" and sta.json["character"] == "Test Bot"


def test_login_to_room_with_no_rooms_only_sets_status(loaded_modules, out_q, monkeypatch):
    monkeypatch.setattr(bot, "room_codes", [])
    run_handler(loaded_modules["login_to_room"], Message(code="IDN", json={}))
    assert [m.code for m in drain(out_q)] == ["STA"]
