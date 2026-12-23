"""!status, !reload, and the owner check."""
import queue
import textwrap

import pytest

import bot
from bot import Dispatcher, Message
from conftest import drain, wait_for


def pm(text, sender="Owner"):
    return Message(code="PRI", json={"character": sender, "message": text})


def chat(text, sender="Owner", channel="ADH-test"):
    return Message(code="MSG", json={"channel": channel, "character": sender, "message": text})


@pytest.fixture
def owner_cmds(loaded_modules, monkeypatch, out_q):
    monkeypatch.setattr(bot, "owners", ["Owner"])
    return loaded_modules["owner_commands"]


def run(module, msg):
    q = queue.Queue()
    q.put(msg)
    module.handler(q)


# ---------------------------------------------------------------- owner check

@pytest.mark.parametrize("name, expected", [
    ("Owner", True),
    ("owner", True),
    ("  OWNER ", True),
    ("Someone Else", False),
    ("", False),
])
def test_is_owner(monkeypatch, name, expected):
    monkeypatch.setattr(bot, "owners", ["Owner"])
    assert bot.is_owner(name) is expected


def test_nobody_is_owner_by_default(monkeypatch):
    monkeypatch.setattr(bot, "owners", [])
    assert not bot.is_owner("Anyone")


def test_predicate(owner_cmds):
    assert owner_cmds.predicate(pm("!status"))
    assert owner_cmds.predicate(chat("!reload"))
    assert not owner_cmds.predicate(pm("!statuses"))
    assert not owner_cmds.predicate(pm("status"))
    assert not owner_cmds.predicate(Message(code="PIN"))


@pytest.mark.parametrize("command", ["!status", "!reload"])
def test_non_owner_is_ignored(owner_cmds, out_q, monkeypatch, command):
    monkeypatch.setattr(bot, "reload_modules", lambda: pytest.fail("non-owner triggered a reload"))
    run(owner_cmds, pm(command, sender="Random Person"))
    assert drain(out_q) == []


# ---------------------------------------------------------------- reply()

def test_reply_goes_back_where_it_came_from(out_q):
    bot.reply(pm("hi", sender="Moo"), "pm reply")
    bot.reply(chat("hi", channel="ADH-1"), "room reply")
    a, b = drain(out_q)
    assert (a.code, a.json) == ("PRI", {"recipient": "Moo", "message": "pm reply"})
    assert (b.code, b.json) == ("MSG", {"channel": "ADH-1", "message": "room reply"})


# ---------------------------------------------------------------- !status

def test_status_reports_uptime_modules_and_problems(owner_cmds, out_q, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # crash goes to error.log here
    monkeypatch.setattr(bot, "start_time", bot.time.time() - 3725)  # 1h 2m 5s

    def crasher(msg_pipe):
        msg_pipe.get()
        raise RuntimeError("boom")

    d = Dispatcher()
    d.register_module(lambda q: q.get(), lambda m: False)
    crashing = d.register_module(crasher, lambda m: m.code == "CRASH")
    d.load_errors = [("broken_module", "SyntaxError: oops")]
    monkeypatch.setattr(bot, "dispatcher", d, raising=False)

    d.send(Message(code="CRASH"))
    assert wait_for(lambda: not crashing.is_alive())

    run(owner_cmds, pm("!status"))
    [reply] = drain(out_q)
    text = reply.json["message"]

    assert reply.code == "PRI" and reply.json["recipient"] == "Owner"
    assert "Online for 1h 2m 5s" in text
    assert "Running modules (1)" in text
    assert "RuntimeError: boom" in text
    assert "broken_module (SyntaxError: oops)" in text
    assert "Messages waiting to send: 0" in text


@pytest.mark.parametrize("seconds, expected", [
    (5, "5s"),
    (65, "1m 5s"),
    (3600, "1h 0s"),
    (90061, "1d 1h 1m 1s"),
])
def test_format_duration(owner_cmds, seconds, expected):
    assert owner_cmds.format_duration(seconds) == expected


# ---------------------------------------------------------------- !reload

def test_reload_reports_loaded_and_failed_modules(owner_cmds, out_q, monkeypatch):
    monkeypatch.setattr(bot, "reload_modules", lambda: (["a", "b"], [("c", "ValueError: nope")]))
    run(owner_cmds, chat("!reload", channel="ADH-1"))
    [reply] = drain(out_q)
    assert reply.code == "MSG" and reply.json["channel"] == "ADH-1"
    assert "Reloaded 2 modules: a, b" in reply.json["message"]
    assert "c (ValueError: nope)" in reply.json["message"]


def test_reload_failure_keeps_old_modules(owner_cmds, out_q, monkeypatch):
    def broken():
        raise bot.InvalidModuleError("Your module named (\"x\") needs a handler")
    monkeypatch.setattr(bot, "reload_modules", broken)

    run(owner_cmds, pm("!reload"))
    [reply] = drain(out_q)
    assert "old modules are still running" in reply.json["message"]
    assert '"x"' in reply.json["message"]


# ---------------------------------------------------------------- reload_modules() for real

def write_module(folder, name, reply_text):
    (folder / f"{name}.py").write_text(textwrap.dedent(f"""
        from BotState import Bot
        HasHelpInfo = False
        def handler(msg_pipe):
            msg = msg_pipe.get()
            Bot.send_out(Bot.Message(code="PIN", json={{"from": {reply_text!r}}}))
        def predicate(msg):
            return msg.code == "TST"
    """))


def test_reload_picks_up_edited_modules_and_stops_old_threads(tmp_path, monkeypatch, out_q):
    log = tmp_path / "error.log"
    d = Dispatcher()
    monkeypatch.setattr(bot, "dispatcher", d, raising=False)

    write_module(tmp_path, "tst_reloadable", "v1")
    bot.reload_modules(tmp_path, log)
    d.start()
    old_module = d.threadpool[0]

    d.send(Message(code="TST"))
    assert out_q.get(timeout=2).json["from"] == "v1"

    # Edit the file on disk and reload.
    write_module(tmp_path, "tst_reloadable", "v2")
    loaded, errors = bot.reload_modules(tmp_path, log)
    assert loaded == ["tst_reloadable"] and errors == []

    d.send(Message(code="TST"))
    assert out_q.get(timeout=2).json["from"] == "v2"
    assert wait_for(lambda: not old_module.is_alive()), "old module thread kept running after reload"
    assert drain(out_q) == []  # only the new version answered


def test_reload_with_invalid_module_keeps_old_ones_running(tmp_path, monkeypatch, out_q):
    log = tmp_path / "error.log"
    d = Dispatcher()
    monkeypatch.setattr(bot, "dispatcher", d, raising=False)
    write_module(tmp_path, "tst_keeper", "still here")
    bot.reload_modules(tmp_path, log)
    d.start()

    (tmp_path / "tst_bad.py").write_text("HasHelpInfo = False\n")  # no handler/predicate
    with pytest.raises(bot.InvalidModuleError):
        bot.reload_modules(tmp_path, log)

    d.send(Message(code="TST"))
    assert out_q.get(timeout=2).json["from"] == "still here"


def test_reload_registers_newly_added_modules_and_help_lists_them(tmp_path, monkeypatch, out_q):
    log = tmp_path / "error.log"
    d = Dispatcher()
    monkeypatch.setattr(bot, "dispatcher", d, raising=False)
    write_module(tmp_path, "tst_existing", "old")
    bot.reload_modules(tmp_path, log)
    d.start()

    # Drop a brand new command module into the folder, then reload.
    (tmp_path / "tst_new_ping.py").write_text(textwrap.dedent("""
        from BotState import Bot
        HasHelpInfo = True
        command_name = "!tstping"
        command_description = "pong"
        def handler(msg_pipe):
            Bot.reply(msg_pipe.get(), "pong")
        def predicate(msg):
            return msg.code == "PRI" and Bot.proper_command(msg.json["message"], "!tstping")
    """))
    loaded, errors = bot.reload_modules(tmp_path, log)
    assert loaded == ["tst_existing", "tst_new_ping"] and errors == []

    d.send(pm("!tstping"))
    assert out_q.get(timeout=2).json["message"] == "pong"
    assert [m.cmdname for m in d.threadpool if m.isPublicFacingCommand] == ["!tstping"]
