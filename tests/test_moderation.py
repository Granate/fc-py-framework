"""Channel op tracking, !kick / !timeout / !desc, and automod."""
import queue

import pytest

import bot
from bot import Message
from conftest import drain

ROOM = "ADH-room"


def pm(text, sender="Owner"):
    return Message(code="PRI", json={"character": sender, "message": text})


def chat(text, sender="Owner", channel=ROOM):
    return Message(code="MSG", json={"channel": channel, "character": sender, "message": text})


def run(module, msg):
    q = queue.Queue()
    q.put(msg)
    module.handler(q)


@pytest.fixture
def setup(monkeypatch, out_q):
    monkeypatch.setattr(bot, "owners", ["Owner"])
    monkeypatch.setattr(bot, "room_codes", [ROOM])
    monkeypatch.setattr(bot, "botname", "Lispan Al-Ghaib")
    monkeypatch.setattr(bot, "channel_ops", {})
    return out_q


# ---------------------------------------------------------------- op tracking (bot.py)

def test_tracks_ops_from_server_messages(setup):
    bot.track_channel_state(Message(code="COL", json={"channel": ROOM, "oplist": ["Owner", "", "Mod One"]}))
    assert bot.is_channel_op(ROOM, "mod one")
    assert bot.is_channel_op("adh-ROOM", "Owner")  # case-insensitive
    assert not bot.is_channel_op(ROOM, "Random")

    bot.track_channel_state(Message(code="COA", json={"channel": ROOM, "character": "New Mod"}))
    assert bot.is_channel_op(ROOM, "New Mod")

    bot.track_channel_state(Message(code="COR", json={"channel": ROOM, "character": "Mod One"}))
    assert not bot.is_channel_op(ROOM, "Mod One")


def test_op_removal_for_unknown_channel_is_harmless(setup):
    bot.track_channel_state(Message(code="COR", json={"channel": "ADH-other", "character": "X"}))
    assert not bot.is_channel_op("ADH-other", "X")


def test_is_room(setup):
    assert bot.is_room("adh-room")
    assert not bot.is_room("Frontpage")


def test_status_shows_whether_bot_is_op(setup, loaded_modules, monkeypatch):
    monkeypatch.setattr(bot, "dispatcher", bot.Dispatcher(), raising=False)
    owner_cmds = loaded_modules["owner_commands"]

    run(owner_cmds, pm("!status"))
    assert "Rooms: ADH-room (not op)" in drain(setup)[0].json["message"]

    bot.track_channel_state(Message(code="COA", json={"channel": ROOM, "character": "Lispan Al-Ghaib"}))
    run(owner_cmds, pm("!status"))
    assert "Rooms: ADH-room (op)" in drain(setup)[0].json["message"]


# ---------------------------------------------------------------- !kick / !timeout / !desc

@pytest.fixture
def mod(loaded_modules):
    return loaded_modules["moderation_commands"]


def sent(out_q):
    return [(m.code, m.json) for m in drain(out_q)]


def test_kick_in_room(setup, mod):
    run(mod, chat("!kick Some Person"))
    [(code, json), (reply_code, reply)] = sent(setup)
    assert (code, json) == ("CKU", {"channel": ROOM, "character": "Some Person"})
    assert reply_code == "MSG" and "Kicking Some Person" in reply["message"]


def test_kick_from_pm_uses_the_only_room(setup, mod):
    run(mod, pm("!kick Some Person"))
    (code, json), (reply_code, _) = sent(setup)
    assert (code, json) == ("CKU", {"channel": ROOM, "character": "Some Person"})
    assert reply_code == "PRI"


def test_pm_with_several_rooms_asks_which(setup, mod, monkeypatch):
    monkeypatch.setattr(bot, "room_codes", [ROOM, "ADH-two"])
    run(mod, pm("!kick Some Person"))
    [(code, json)] = sent(setup)
    assert code == "PRI" and "more than one room" in json["message"]


def test_pm_with_no_rooms_explains(setup, mod, monkeypatch):
    monkeypatch.setattr(bot, "room_codes", [])
    run(mod, pm("!kick Some Person"))
    [(code, json)] = sent(setup)
    assert "not set to join any rooms" in json["message"]


def test_timeout_name_with_spaces(setup, mod):
    run(mod, chat("!timeout Some Long Name 30"))
    (code, json), _ = sent(setup)
    assert (code, json) == ("CTU", {"channel": ROOM, "character": "Some Long Name", "length": 30})


@pytest.mark.parametrize("text, expected", [
    ("!timeout", "Usage"),
    ("!timeout Bob", "Usage"),
    ("!timeout Some Name", "Usage"),
    ("!timeout Bob 0", "1 to 90"),
    ("!timeout Bob 91", "1 to 90"),
])
def test_timeout_bad_input(setup, mod, text, expected):
    run(mod, chat(text))
    [(code, json)] = sent(setup)
    assert code == "MSG" and expected in json["message"]


def test_kick_without_name_shows_usage(setup, mod):
    run(mod, chat("!kick"))
    [(code, json)] = sent(setup)
    assert "Usage" in json["message"]


def test_desc(setup, mod):
    run(mod, pm("!desc Welcome! Be nice."))
    (code, json), _ = sent(setup)
    assert (code, json) == ("CDS", {"channel": ROOM, "description": "Welcome! Be nice."})


@pytest.mark.parametrize("text", ["!kick Owner", "!timeout Bob 5", "!desc hacked"])
def test_non_owners_cannot_moderate(setup, mod, text):
    run(mod, chat(text, sender="Random Person"))
    assert sent(setup) == []


def test_moderation_predicate(mod):
    assert mod.predicate(chat("!kick x"))
    assert mod.predicate(pm("!timeout x 5"))
    assert not mod.predicate(chat("!kickstart"))


# ---------------------------------------------------------------- automod

@pytest.fixture
def automod(loaded_modules, setup, monkeypatch):
    m = loaded_modules["automod"]
    m.recent_messages.clear()
    m.strikes.clear()
    m.last_notified.clear()
    monkeypatch.setattr(m, "ENFORCE", True)
    monkeypatch.setattr(m, "BANNED_WORDS", ["badword"])
    monkeypatch.setattr(m, "BLOCK_LINKS", True)
    return m


def flood(automod, sender="Spammer", count=None, start=1000.0, gap=0.5):
    count = count or automod.FLOOD_MAX_MESSAGES
    for i in range(count):
        automod.check(chat("hi", sender=sender), start + i * gap)


def test_automod_only_watches_its_rooms(automod):
    assert automod.predicate(chat("hi"))
    assert not automod.predicate(chat("hi", channel="ADH-elsewhere"))
    assert not automod.predicate(pm("hi"))


def test_flood_gets_a_timeout(automod, setup):
    flood(automod)
    [(code, json)] = sent(setup)
    assert (code, json) == ("CTU", {"channel": ROOM, "character": "Spammer", "length": automod.TIMEOUT_MINUTES})


def test_normal_chatting_is_not_a_flood(automod, setup):
    flood(automod, count=20, gap=automod.FLOOD_WINDOW_SECONDS)  # one message per window
    assert sent(setup) == []


def test_banned_word_warns_then_times_out(automod, setup):
    automod.check(chat("this is a BadWord!", sender="Rude"), 1000)
    [(code, json)] = sent(setup)
    assert code == "MSG" and "Rude, please stop using a banned word" in json["message"]

    automod.check(chat("badword again", sender="Rude"), 1010)
    [(code, json)] = sent(setup)
    assert code == "CTU" and json["character"] == "Rude"


def test_banned_word_must_be_a_whole_word(automod, setup):
    automod.check(chat("badwords are part of other words like notbadword"), 1000)
    automod.check(chat("badwordy"), 1001)
    assert sent(setup) == []


def test_strikes_expire(automod, setup):
    automod.check(chat("badword", sender="Rude"), 1000)
    later = 1000 + automod.STRIKE_MEMORY_MINUTES * 60 + 1
    automod.check(chat("badword", sender="Rude"), later)
    codes = [c for c, _ in sent(setup)]
    assert codes == ["MSG", "MSG"]  # two warnings, no timeout


@pytest.mark.parametrize("text", ["see https://example.com", "www.example.com", "[url=x]link[/url]"])
def test_links_are_strikes_when_blocked(automod, setup, text):
    automod.check(chat(text, sender="Linker"), 1000)
    [(code, json)] = sent(setup)
    assert "posting links" in json["message"]


def test_links_allowed_by_default(automod, setup, monkeypatch):
    monkeypatch.setattr(automod, "BLOCK_LINKS", False)
    automod.check(chat("https://example.com", sender="Linker"), 1000)
    assert sent(setup) == []


@pytest.mark.parametrize("who", ["Owner", "Lispan Al-Ghaib", "Room Mod"])
def test_never_acts_on_owners_ops_or_itself(automod, setup, who):
    bot.track_channel_state(Message(code="COL", json={"channel": ROOM, "oplist": ["", "Room Mod"]}))
    flood(automod, sender=who)
    automod.check(chat("badword", sender=who), 2000)
    automod.check(chat("badword", sender=who), 2001)
    assert sent(setup) == []


def test_dry_run_only_reports_to_owners(automod, setup, monkeypatch):
    monkeypatch.setattr(automod, "ENFORCE", False)
    flood(automod)
    [(code, json)] = sent(setup)
    assert code == "PRI" and json["recipient"] == "Owner"
    assert "Would time out Spammer" in json["message"]


def test_dry_run_does_not_spam_owners(automod, setup, monkeypatch):
    monkeypatch.setattr(automod, "ENFORCE", False)
    for i in range(5):
        automod.check(chat("badword", sender="Rude"), 1000 + i)
    assert len(sent(setup)) == 1  # one PM, the rest only go to the console


def test_automod_is_off_by_default(loaded_modules):
    assert loaded_modules["automod"].ENFORCE is False
