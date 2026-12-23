"""Checks that THIS copy of the bot is configured and ready to log in.

These skip (rather than fail) when something isn't set up yet, so the rest of the
suite still passes on a fresh checkout. Run `py -m pytest -rs` to see what's missing.
"""
import json

import pytest

import bot


def test_credentials_are_filled_in():
    path = bot.BOT_DIR / "bot_credentials.txt"
    if not path.exists():
        pytest.skip("bot_credentials.txt doesn't exist yet. Copy bot_credentials.example.txt to bot_credentials.txt and fill it in.")
    creds = json.loads(path.read_text(encoding="utf-8"))
    missing = [k for k in bot.REQUIRED_CREDENTIALS if str(creds.get(k, "")).strip() == ""]
    if missing:
        pytest.skip("bot_credentials.txt is missing: " + ", ".join(missing))


def test_room_is_configured():
    creds = json.loads((bot.BOT_DIR / "bot_credentials.txt").read_text(encoding="utf-8"))
    if not bot._string_list(creds.get("room_code")):
        pytest.skip('No "room_code" in bot_credentials.txt, so the bot won\'t join any rooms.')


def test_owner_is_configured():
    creds = json.loads((bot.BOT_DIR / "bot_credentials.txt").read_text(encoding="utf-8"))
    if not creds.get("owners"):
        pytest.skip('No "owners" in bot_credentials.txt, so nobody can use !status or !reload. '
                    'Add e.g. "owners": ["Your Character Name"]')
