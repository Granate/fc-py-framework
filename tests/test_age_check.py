"""Age checks on room members. The F-list API is faked; nothing here makes real requests."""
import queue

import pytest

import bot
from bot import Message
from conftest import drain

ROOM = "ADH-room"
AGE_ID = "1"
APPARENT_ID = "64"


def run(module, msg):
    q = queue.Queue()
    q.put(msg)
    module.handler(q)


def ich(*names):
    return Message(code="ICH", json={"channel": ROOM, "mode": "chat", "users": [{"identity": n} for n in names]})


def jch(name, channel=ROOM):
    return Message(code="JCH", json={"channel": channel, "character": {"identity": name}, "title": "Room"})


@pytest.fixture
def ages(loaded_modules, monkeypatch, out_q):
    """The age_check module with a fake F-list. Fill profiles[name] = {infotag id: value}."""
    m = loaded_modules["age_check"]
    profiles = {}
    lookups = []

    def fake_api(endpoint, data):
        if endpoint == "mapping-list.php":
            return {"infotags": [{"id": AGE_ID, "name": "Age"}, {"id": APPARENT_ID, "name": "Apparent Age"},
                                 {"id": "2", "name": "Gender"}], "error": ""}
        lookups.append(data["name"])
        if data["name"] not in profiles:
            raise m.LookupFailed("Character not found.")
        return {"name": data["name"], "infotags": profiles[data["name"]], "error": ""}

    monkeypatch.setattr(m, "_api", fake_api)
    monkeypatch.setattr(m, "SCAN_START_DELAY_SECONDS", 0)
    monkeypatch.setattr(m, "ENFORCE", True)
    monkeypatch.setattr(bot, "getTicket", lambda force=False: "ticket")
    monkeypatch.setattr(bot, "owners", ["Owner"])
    monkeypatch.setattr(bot, "room_codes", [ROOM])
    monkeypatch.setattr(bot, "botname", "Lispan Al-Ghaib")
    monkeypatch.setattr(bot, "channel_ops", {})
    m._cache.clear()
    m._infotag_ids.clear()
    m.profiles, m.lookups = profiles, lookups  # handy for tests
    yield m
    m._cache.clear()
    m._infotag_ids.clear()


def sent(out_q):
    return [(m.code, m.json) for m in drain(out_q)]


# ---------------------------------------------------------------- judging an age

@pytest.mark.parametrize("age, verdict", [
    ("25", "adult"),
    ("18", "adult"),
    ("18+", "adult"),
    ("Mid-20s", "adult"),
    ("1,000 years", "adult"),
    ("19.5", "adult"),
    ("21 (looks 30)", "adult"),
    ("17", "minor"),
    ("16 years old", "minor"),
    ("17.9", "minor"),
    ("", "missing"),
    ("   ", "missing"),
    (None, "missing"),
    ("Adult", "unclear"),
    ("Ageless", "unclear"),
    ("???", "unclear"),
    ("17, turns 18 soon", "unclear"),
    ("19 but a cub", "unclear"),
    ("Teen", "unclear"),
    ("CUBS", "unclear"),
    ("Nineteen", "unclear"),     # no number, but "teen" inside a word is not a red flag
    ("20 (not a kidnapper)", "adult"),
])
def test_judge_age(ages, age, verdict):
    assert ages.judge_age(age)[0] == verdict


def test_judge_age_detail_quotes_the_profile(ages):
    assert ages.judge_age("16")[1] == 'age is "16"'


# ---------------------------------------------------------------- scanning the room

def test_scan_kicks_minors_and_reports_once(ages, out_q):
    ages.profiles.update({
        "Adult Person": {AGE_ID: "30"},
        "Young Person": {AGE_ID: "16"},
        "No Age": {"2": "Male"},
        "Vague": {AGE_ID: "Adult"},
    })
    run(ages, ich("Adult Person", "Young Person", "No Age", "Vague"))

    messages = sent(out_q)
    assert ("CKU", {"channel": ROOM, "character": "Young Person"}) in messages
    pms = [json for code, json in messages if code == "PRI"]
    assert len(pms) == 1  # one summary, not one PM per person
    text = pms[0]["message"]
    assert pms[0]["recipient"] == "Owner"
    assert "Checked 4 people" in text
    assert 'Kicked Young Person: age is "16"' in text
    assert "Check No Age: no age on profile" in text
    assert 'Check Vague: age is "Adult" (no number)' in text
    assert "Adult Person" not in text


def test_all_adults_means_no_messages(ages, out_q):
    ages.profiles.update({"A": {AGE_ID: "20"}, "B": {AGE_ID: "45"}})
    run(ages, ich("A", "B"))
    assert sent(out_q) == []


def test_owners_ops_and_bot_are_never_checked(ages, out_q):
    bot.track_channel_state(Message(code="COL", json={"channel": ROOM, "oplist": ["", "Room Mod"]}))
    run(ages, ich("Owner", "Room Mod", "Lispan Al-Ghaib"))
    assert ages.lookups == []
    assert sent(out_q) == []


def test_new_joiner_is_checked(ages, out_q):
    ages.profiles["Newbie"] = {AGE_ID: "15"}
    run(ages, jch("Newbie"))
    (code, json), (pm_code, pm) = sent(out_q)
    assert (code, json) == ("CKU", {"channel": ROOM, "character": "Newbie"})
    assert "Someone joined ADH-room" in pm["message"]


def test_dry_run_kicks_nobody(ages, out_q, monkeypatch):
    monkeypatch.setattr(ages, "ENFORCE", False)
    ages.profiles["Newbie"] = {AGE_ID: "15"}
    run(ages, jch("Newbie"))
    [(code, json)] = sent(out_q)
    assert code == "PRI"
    assert "dry run" in json["message"] and "Would kick Newbie" in json["message"]


def test_profile_errors_ping_owner(ages, out_q):
    run(ages, jch("Ghost"))  # not in fake profiles -> "Character not found."
    [(code, json)] = sent(out_q)
    assert code == "PRI" and "couldn't check profile (Character not found.)" in json["message"]


def test_childlike_apparent_age_pings_owner(ages, out_q):
    ages.profiles["Sneaky"] = {AGE_ID: "500", APPARENT_ID: "12"}
    run(ages, jch("Sneaky"))
    messages = sent(out_q)
    assert all(code != "CKU" for code, _ in messages)
    assert 'apparent age is "12"' in messages[0][1]["message"]


def test_results_are_cached(ages, out_q):
    ages.profiles["Regular"] = {AGE_ID: "30"}
    run(ages, jch("Regular"))
    run(ages, jch("Regular"))
    assert ages.lookups == ["Regular"]


def test_failed_lookups_are_not_cached(ages, out_q):
    run(ages, jch("Ghost"))
    ages.profiles["Ghost"] = {AGE_ID: "30"}
    run(ages, jch("Ghost"))
    assert ages.lookups == ["Ghost", "Ghost"]


def test_only_watches_its_rooms(ages):
    assert ages.predicate(jch("x"))
    assert not ages.predicate(jch("x", channel="ADH-elsewhere"))
    assert not ages.predicate(Message(code="MSG", json={"channel": ROOM, "character": "x", "message": "hi"}))


# ---------------------------------------------------------------- !agecheck

def pm(text, sender="Owner"):
    return Message(code="PRI", json={"character": sender, "message": text})


@pytest.mark.parametrize("age, expected", [
    ("30", 'Someone: age is "30", OK.'),
    ("16", 'Someone: age is "16", would be kicked.'),
    ("", "Someone: no age on profile, would ping owners."),
])
def test_agecheck_command(ages, out_q, age, expected):
    ages.profiles["Someone"] = {AGE_ID: age}
    run(ages, pm("!agecheck Someone"))
    [(code, json)] = sent(out_q)
    assert code == "PRI" and json["message"] == expected


def test_agecheck_is_owner_only(ages, out_q):
    ages.profiles["Someone"] = {AGE_ID: "16"}
    run(ages, pm("!agecheck Someone", sender="Random"))
    assert sent(out_q) == [] and ages.lookups == []


def test_agecheck_without_name(ages, out_q):
    run(ages, pm("!agecheck"))
    [(_, json)] = sent(out_q)
    assert "Usage" in json["message"]


# ---------------------------------------------------------------- the real HTTP call shape

def test_api_requests_look_right(loaded_modules, monkeypatch):
    m = loaded_modules["age_check"]
    calls = []

    class FakeResponse:
        def json(self):
            return {"error": "", "infotags": {}}

    def fake_post(url, data, timeout):
        calls.append((url, data))
        return FakeResponse()

    monkeypatch.setattr(m.requests, "post", fake_post)
    monkeypatch.setattr(m, "LOOKUP_DELAY_SECONDS", 0)
    monkeypatch.setattr(bot, "getTicket", lambda force=False: "the-ticket")
    monkeypatch.setattr(bot, "username", "account")

    m.fetch_profile("Some Name")
    url, data = calls[0]
    assert url == "https://www.f-list.net/json/api/character-data.php"
    assert data == {"account": "account", "ticket": "the-ticket", "name": "Some Name"}


def test_api_errors_become_lookup_failures(loaded_modules, monkeypatch):
    m = loaded_modules["age_check"]

    class FakeResponse:
        def json(self):
            return {"error": "Invalid ticket."}

    monkeypatch.setattr(m.requests, "post", lambda url, data, timeout: FakeResponse())
    monkeypatch.setattr(m, "LOOKUP_DELAY_SECONDS", 0)
    with pytest.raises(m.LookupFailed, match="Invalid ticket"):
        m._api("character-data.php", {})


def test_invalid_ticket_gets_a_fresh_one_and_retries(loaded_modules, monkeypatch):
    m = loaded_modules["age_check"]
    tickets_used = []

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    def fake_post(url, data, timeout):
        tickets_used.append(data["ticket"])
        if data["ticket"] == "stale":
            return FakeResponse({"error": "Invalid ticket."})
        return FakeResponse({"error": "", "infotags": {"1": "30"}})

    monkeypatch.setattr(m.requests, "post", fake_post)
    monkeypatch.setattr(m, "LOOKUP_DELAY_SECONDS", 0)
    monkeypatch.setattr(bot, "getTicket", lambda force=False: "fresh" if force else "stale")

    assert m.fetch_profile("Someone")["infotags"] == {"1": "30"}
    assert tickets_used == ["stale", "fresh"]


def test_other_errors_are_not_retried(loaded_modules, monkeypatch):
    m = loaded_modules["age_check"]
    calls = []

    class FakeResponse:
        def json(self):
            return {"error": "Character not found."}

    monkeypatch.setattr(m.requests, "post", lambda url, data, timeout: calls.append(1) or FakeResponse())
    monkeypatch.setattr(m, "LOOKUP_DELAY_SECONDS", 0)
    monkeypatch.setattr(bot, "getTicket", lambda force=False: "t")
    with pytest.raises(m.LookupFailed, match="not found"):
        m.fetch_profile("Nobody")
    assert len(calls) == 1


def test_age_check_is_off_by_default(loaded_modules):
    assert loaded_modules["age_check"].ENFORCE is False
