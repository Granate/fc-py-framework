import queue

import pytest

import bot
from bot import Dispatcher, Message
from conftest import wait_for


@pytest.fixture(autouse=True)
def _run_in_tmp(tmp_path, monkeypatch):
    # Module crashes write error.log to the current folder; keep that out of the repo.
    monkeypatch.chdir(tmp_path)


def collecting_handler(results):
    def handler(msg_pipe):
        results.put(msg_pipe.get())
    return handler


def test_only_sends_messages_the_predicate_wants():
    results = queue.Queue()
    d = Dispatcher()
    d.register_module(collecting_handler(results), lambda m: m.code == "MSG")

    d.send(Message(code="PRI", json={"message": "private"}))
    d.send(Message(code="MSG", json={"message": "public"}))

    got = results.get(timeout=2)
    assert got.json["message"] == "public"
    assert results.empty()


def test_every_interested_module_gets_the_message():
    a, b = queue.Queue(), queue.Queue()
    d = Dispatcher()
    d.register_module(collecting_handler(a), lambda m: True)
    d.register_module(collecting_handler(b), lambda m: True)

    d.send(Message(code="PIN"))

    assert a.get(timeout=2).code == "PIN"
    assert b.get(timeout=2).code == "PIN"


def test_predicate_returning_none_removes_module(tmp_path):
    d = Dispatcher()
    d.register_module(collecting_handler(queue.Queue()), lambda m: None)

    d.send(Message(code="PIN"))

    assert d.threadpool == []
    assert (tmp_path / "error.log").exists()


def test_predicate_crash_removes_only_that_module():
    good = queue.Queue()
    d = Dispatcher()
    d.register_module(collecting_handler(queue.Queue()), lambda m: 1 / 0)
    d.register_module(collecting_handler(good), lambda m: True)

    d.send(Message(code="PIN"))

    assert len(d.threadpool) == 1
    assert good.get(timeout=2).code == "PIN"


def test_handler_crash_is_logged_and_module_is_dropped(tmp_path):
    def bad_handler(msg_pipe):
        msg_pipe.get()
        raise RuntimeError("boom")

    good = queue.Queue()
    d = Dispatcher()
    d.register_module(bad_handler, lambda m: True)
    d.register_module(collecting_handler(good), lambda m: True)

    d.send(Message(code="PIN"))
    bad_module = d.threadpool[0]
    assert wait_for(lambda: not bad_module.is_alive())
    assert "boom" in (tmp_path / "error.log").read_text()

    # The next message cleans up the dead module, and the healthy one keeps working.
    d.send(Message(code="PIN"))
    assert bad_module not in d.threadpool
    assert good.get(timeout=2).code == "PIN"
    assert good.get(timeout=2).code == "PIN"


def test_stopping_a_module_ends_its_thread():
    d = Dispatcher()
    m = d.register_module(lambda q: q.get(), lambda msg: True)
    d.start()
    assert m.is_alive()

    m.stop()
    assert wait_for(lambda: not m.is_alive())


def test_stop_gets_past_a_modules_own_except_exception():
    def stubborn(msg_pipe):
        try:
            msg_pipe.get()
        except Exception:
            pass  # a module shouldn't be able to swallow the stop signal

    d = Dispatcher()
    m = d.register_module(stubborn, lambda msg: True)
    d.start()
    m.stop()
    assert wait_for(lambda: not m.is_alive())


def test_crashed_module_is_stopped_and_remembered(tmp_path):
    def bad_handler(msg_pipe):
        msg_pipe.get()
        raise ValueError("nope")

    d = Dispatcher()
    m = d.register_module(bad_handler, lambda msg: True)
    d.send(Message(code="PIN"))
    assert wait_for(lambda: not m.is_alive())

    running, problems = d.status()
    assert running == []
    assert problems == [("test_dispatcher", "ValueError: nope")]

    d.send(Message(code="PIN"))  # cleans it out of the pool
    assert d.threadpool == []
    assert d.dropped == [("test_dispatcher", "ValueError: nope")]


def test_send_out_puts_message_on_output_queue(out_q):
    msg = Message(code="PIN")
    bot.send_out(msg)
    assert out_q.get_nowait() is msg
