import pytest

import bot
from bot import Message


def test_parses_raw_server_message():
    msg = Message(raw='PRI {"character": "Moo", "message": "Hiya!"}')
    assert msg.code == "PRI"
    assert msg.json == {"character": "Moo", "message": "Hiya!"}


def test_code_only_message_has_empty_json():
    msg = Message(raw="PIN")
    assert msg.code == "PIN"
    assert msg.json == {}


def test_str_is_valid_protocol_and_round_trips():
    original = Message(code="MSG", json={"channel": "development", "message": "Hi there ✨"})
    text = str(original)

    assert text.startswith("MSG {")
    parsed = Message(raw=text)
    assert parsed.code == "MSG"
    assert parsed.json == original.json


def test_messages_do_not_share_json_dicts():
    a = Message(code="PIN")
    a.json["oops"] = True
    b = Message(code="PIN")
    assert b.json == {}


@pytest.mark.parametrize("number", [2, 9, 30, 31, 33, 39, 40])
def test_fatal_server_errors_stop_the_bot(number):
    with pytest.raises(SystemExit):
        Message(raw='ERR {"number": %d, "message": "bye"}' % number)


def test_non_fatal_server_error_does_not_stop_the_bot():
    msg = Message(raw='ERR {"number": 4, "message": "Identification failed."}')
    assert msg.json["number"] == 4


def test_malformed_message_stops_the_bot():
    with pytest.raises(SystemExit):
        Message(raw="MSG {this is not json")


@pytest.mark.parametrize("text, cmd, expected", [
    ("!echo", "!echo", True),
    ("!echo hello there", "!echo", True),
    ("!echoes", "!echo", False),
    ("hello !echo", "!echo", False),
    ("", "!echo", False),
])
def test_proper_command(text, cmd, expected):
    assert bot.proper_command(text, cmd) is expected
