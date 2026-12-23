"""Credentials, login tickets, and module loading."""
import json
import textwrap

import pytest

import bot


# ---------------------------------------------------------------- credentials

GOOD_CREDS = {
    "username": "account",
    "password": "hunter2",
    "bot_name": "Test Bot",
    "bot_user_agent_name": "Test Bot for testing",
    "bot_version": "0.0.1",
}


@pytest.fixture
def restore_cred_globals(monkeypatch):
    for name in ["username", "password", "botname", "cname", "cversion"]:
        monkeypatch.setattr(bot, name, getattr(bot, name))


def test_load_credentials_sets_bot_globals(tmp_path, restore_cred_globals):
    path = tmp_path / "creds.txt"
    path.write_text(json.dumps(GOOD_CREDS))

    bot.load_credentials(path)

    assert bot.username == "account"
    assert bot.password == "hunter2"
    assert bot.botname == "Test Bot"
    assert bot.cname == "Test Bot for testing"
    assert bot.cversion == "0.0.1"


@pytest.mark.parametrize("value, expected", [
    (None, []),
    ("Owner Name", ["Owner Name"]),
    (["A", "B", ""], ["A", "B"]),
])
def test_load_credentials_reads_optional_owners(tmp_path, restore_cred_globals, monkeypatch, value, expected):
    monkeypatch.setattr(bot, "owners", [])
    creds = dict(GOOD_CREDS)
    if value is not None:
        creds["owners"] = value
    path = tmp_path / "creds.txt"
    path.write_text(json.dumps(creds))

    bot.load_credentials(path)
    assert bot.owners == expected


@pytest.mark.parametrize("value, expected", [
    (None, []),
    ("", []),
    ("ADH-123", ["ADH-123"]),
    (["ADH-1", " ADH-2 ", ""], ["ADH-1", "ADH-2"]),
])
def test_load_credentials_reads_optional_room_code(tmp_path, restore_cred_globals, monkeypatch, value, expected):
    monkeypatch.setattr(bot, "room_codes", [])
    creds = dict(GOOD_CREDS)
    if value is not None:
        creds["room_code"] = value
    path = tmp_path / "creds.txt"
    path.write_text(json.dumps(creds))

    bot.load_credentials(path)
    assert bot.room_codes == expected


def test_missing_credentials_file_exits(tmp_path):
    with pytest.raises(SystemExit):
        bot.load_credentials(tmp_path / "nope.txt")


def test_example_credentials_file_has_every_field():
    example = json.loads((bot.BOT_DIR / "bot_credentials.example.txt").read_text(encoding="utf-8"))
    for key in bot.REQUIRED_CREDENTIALS + ["owners", "room_code"]:
        assert key in example
    assert all(v in ("", []) for v in example.values()), "example file should not contain real values"


@pytest.mark.parametrize("field", bot.REQUIRED_CREDENTIALS)
@pytest.mark.parametrize("bad_value", ["", "   ", None])
def test_load_credentials_exits_on_missing_field(tmp_path, restore_cred_globals, field, bad_value):
    creds = dict(GOOD_CREDS)
    if bad_value is None:
        del creds[field]
    else:
        creds[field] = bad_value
    path = tmp_path / "creds.txt"
    path.write_text(json.dumps(creds))

    with pytest.raises(SystemExit):
        bot.load_credentials(path)


# ---------------------------------------------------------------- tickets

class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self.payload


@pytest.fixture
def ticket_api(monkeypatch):
    """Fakes F-list's ticket endpoint and resets the ticket cache."""
    calls = []
    responses = []

    def fake_post(url, data):
        calls.append((url, data))
        return responses.pop(0)

    monkeypatch.setattr(bot.requests, "post", fake_post)
    monkeypatch.setattr(bot, "ticket", "")
    monkeypatch.setattr(bot, "tickettime", 0)
    monkeypatch.setattr(bot, "username", "account")
    monkeypatch.setattr(bot, "password", "hunter2")
    return calls, responses


def test_get_ticket_logs_in_with_account(ticket_api):
    calls, responses = ticket_api
    responses.append(FakeResponse({"ticket": "abc", "error": ""}))

    assert bot.getTicket() == "abc"
    url, data = calls[0]
    assert url.startswith("https://www.f-list.net/")
    assert data["account"] == "account"
    assert data["password"] == "hunter2"


def test_get_ticket_is_cached_then_refreshed(ticket_api, monkeypatch):
    calls, responses = ticket_api
    responses += [FakeResponse({"ticket": "first"}), FakeResponse({"ticket": "second"})]

    assert bot.getTicket() == "first"
    assert bot.getTicket() == "first"
    assert len(calls) == 1

    # Pretend 26 minutes have passed.
    monkeypatch.setattr(bot, "tickettime", bot.tickettime - 26 * 60)
    assert bot.getTicket() == "second"
    assert len(calls) == 2


def test_get_ticket_force_skips_the_cache(ticket_api):
    calls, responses = ticket_api
    responses += [FakeResponse({"ticket": "first"}), FakeResponse({"ticket": "second"})]

    assert bot.getTicket() == "first"
    assert bot.getTicket(force=True) == "second"
    assert bot.getTicket() == "second"
    assert len(calls) == 2


def test_get_ticket_failure_exits_without_holding_lock(ticket_api):
    _, responses = ticket_api
    responses.append(FakeResponse({"error": "Login failed."}))

    with pytest.raises(SystemExit):
        bot.getTicket()

    assert bot.ticketlock.acquire(timeout=1), "ticket lock was left locked"
    bot.ticketlock.release()


# ---------------------------------------------------------------- module loading

def write_module(folder, name, source):
    (folder / f"{name}.py").write_text(textwrap.dedent(source))


VALID = """
    HasHelpInfo = False
    def handler(msg_pipe):
        msg_pipe.get()
    def predicate(msg):
        return False
"""


def test_loads_valid_modules_and_skips_botstate(tmp_path):
    write_module(tmp_path, "tst_valid_a", VALID)
    write_module(tmp_path, "tst_valid_b", VALID)
    write_module(tmp_path, "BotState", "raise RuntimeError('should not be imported')")

    mods = bot.load_modules(tmp_path, error_log=tmp_path / "error.log")

    assert sorted(m.__name__ for m in mods) == ["tst_valid_a", "tst_valid_b"]


def test_module_that_crashes_on_import_is_skipped_and_logged(tmp_path):
    write_module(tmp_path, "tst_ok", VALID)
    write_module(tmp_path, "tst_crashes", "raise ValueError('kaboom')")

    mods = bot.load_modules(tmp_path, error_log=tmp_path / "error.log")

    assert [m.__name__ for m in mods] == ["tst_ok"]
    assert "kaboom" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("name, source", [
    ("tst_no_handler", """
        HasHelpInfo = False
        def predicate(msg): return False
    """),
    ("tst_handler_not_function", """
        HasHelpInfo = False
        handler = 5
        def predicate(msg): return False
    """),
    ("tst_no_predicate", """
        HasHelpInfo = False
        def handler(msg_pipe): msg_pipe.get()
    """),
    ("tst_no_helpinfo_flag", """
        def handler(msg_pipe): msg_pipe.get()
        def predicate(msg): return False
    """),
    ("tst_help_missing_name", """
        HasHelpInfo = True
        command_description = "x"
        def handler(msg_pipe): msg_pipe.get()
        def predicate(msg): return False
    """),
    ("tst_help_missing_description", """
        HasHelpInfo = True
        command_name = "!x"
        def handler(msg_pipe): msg_pipe.get()
        def predicate(msg): return False
    """),
])
def test_malformed_module_is_rejected(tmp_path, name, source):
    write_module(tmp_path, name, source)
    with pytest.raises(bot.InvalidModuleError, match=name):
        bot.load_modules(tmp_path, error_log=tmp_path / "error.log")
