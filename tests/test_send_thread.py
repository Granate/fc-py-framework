import queue
import threading

import pytest

import bot
from bot import Message
from conftest import wait_for


class FakeConnection:
    def __init__(self):
        self.sent = []

    def send_text(self, text):
        self.sent.append(text)


@pytest.fixture
def sender(monkeypatch):
    """Starts send_thread against a fake websocket. Sleeps are recorded instead of slept."""
    waits = []
    monkeypatch.setattr(bot, "sleep", waits.append)

    conn = FakeConnection()
    q = queue.Queue()
    threading.Thread(target=bot.send_thread, args=(conn, q), daemon=True).start()
    return conn, q, waits


def test_sends_messages_in_order(sender):
    conn, q, _ = sender
    for i in range(3):
        q.put(Message(code="MSG", json={"channel": "test", "message": str(i)}))

    assert wait_for(lambda: len(conn.sent) == 3)
    assert [Message(raw=t).json["message"] for t in conn.sent] == ["0", "1", "2"]


def test_waits_about_a_second_between_messages(sender):
    conn, q, waits = sender
    for i in range(3):
        q.put(Message(code="PIN"))

    assert wait_for(lambda: len(conn.sent) == 3)
    # Every send (including the first, since the thread just started) must wait ~1s.
    assert len(waits) == 3
    assert all(w > 1.0 for w in waits), waits


@pytest.mark.parametrize("code, length, should_send", [
    ("MSG", 4095, True),
    ("MSG", 4096, False),
    ("PRI", 4096, True),
    ("PRI", 48999, True),
    ("PRI", 49000, False),
])
def test_message_length_limits(sender, code, length, should_send):
    conn, q, _ = sender
    key = "recipient" if code == "PRI" else "channel"
    q.put(Message(code=code, json={key: "x", "message": "a" * length}))
    q.put(Message(code="PIN"))  # marker so we know the first one was processed

    assert wait_for(lambda: any(t.startswith("PIN") for t in conn.sent))
    sent_codes = [t[:3] for t in conn.sent]
    assert sent_codes == ([code, "PIN"] if should_send else ["PIN"])
