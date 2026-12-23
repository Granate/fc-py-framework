import pathlib
import queue
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402  (bot.py also puts Modules/ on sys.path)
import BotState  # noqa: E402

# When the bot runs for real, BotState.Bot is the running bot.py (__main__).
# Under pytest, __main__ is pytest itself, so point modules at the imported bot module instead.
# This must happen before any module in Modules/ is loaded.
BotState.Bot = bot


@pytest.fixture
def out_q(monkeypatch):
    """Replaces the bot's outgoing queue so tests can see what Bot.send_out() sent."""
    q = queue.Queue()
    monkeypatch.setattr(bot, "out_q", q, raising=False)
    return q


def drain(q):
    """Return everything currently in a queue as a list."""
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


def wait_for(condition, timeout=2.0):
    """Poll until condition() is truthy, or fail after timeout seconds."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(scope="session")
def loaded_modules(tmp_path_factory):
    """The real modules from Modules/, loaded the same way the bot loads them."""
    error_log = tmp_path_factory.mktemp("logs") / "error.log"
    return {m.__name__: m for m in bot.load_modules(error_log=error_log)}
