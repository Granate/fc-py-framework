from BotState import Bot
import re
import time

import requests

# Checks the Age field on the F-list profile of everyone in your room(s) when the bot joins,
# and of everyone who joins after that.
#
#   Age clearly under MINIMUM_AGE        -> kick (the bot must be a channel op)
#   No age / no number / unclear / odd   -> PM the owners so a human can take a look
#   Clearly an adult                     -> nothing
#
# Owners, channel ops, and the bot itself are never checked.
#
# Owner command:  !agecheck Name   - look up one character right now and show the result.
#
# SAFETY: ENFORCE starts as False ("dry run"): nobody is kicked, owners are told who WOULD be.
# Once you've seen it make the right calls, set ENFORCE = True and use !reload.

# ------------------------------------------------------------------ settings (edit, then !reload)

ENFORCE = False

MINIMUM_AGE = 18

# If any of these words appear in a profile's age, a human should look, even if the number is fine.
# Matched as whole words (plural "s" allowed), case-insensitive.
RED_FLAG_WORDS = ["cub", "child", "kid", "teen", "teenager", "preteen", "minor", "underage", "loli", "shota", "young"]

# F-list API politeness: wait at least this long between profile lookups.
LOOKUP_DELAY_SECONDS = 2

# Remember results for this long so people who leave and rejoin aren't looked up again.
CACHE_MINUTES = 60

# When the bot joins a room, wait a moment so the room's op list arrives before checking anyone.
SCAN_START_DELAY_SECONDS = 5

# ------------------------------------------------------------------

HasHelpInfo = False
OwnerCommands = ["!agecheck"]

API_URL = "https://www.f-list.net/json/api/"

# name (lowercase) -> (time looked up, verdict, detail)
_cache = {}
# infotag name (lowercase) -> infotag id, e.g. {"age": "1"}; filled from F-list's mapping list
_infotag_ids = {}
_last_request = 0.0


class LookupFailed(Exception):
    pass


def predicate(msg):
    if msg.code in ("ICH", "JCH"):
        return Bot.is_room(msg.json.get("channel", ""))
    return msg.code in ("PRI", "MSG") and Bot.proper_command(msg.json.get("message", ""), "!agecheck")


def handler(msg_pipe):
    msg = msg_pipe.get()

    if msg.code == "ICH":
        # Everyone already in the room, sent when the bot joins.
        time.sleep(SCAN_START_DELAY_SECONDS)
        names = [user.get("identity", "") for user in msg.json.get("users", [])]
        check_people(msg.json["channel"], names, joined=False)
    elif msg.code == "JCH":
        # Someone joined the room.
        name = msg.json.get("character", {}).get("identity", "")
        check_people(msg.json["channel"], [name], joined=True)
    else:
        manual_check(msg)


# ------------------------------------------------------------------ deciding

def judge_age(age_text):
    """Returns (verdict, detail). verdict is "adult", "minor", "missing" or "unclear"."""
    text = str(age_text or "").strip()
    if not text:
        return "missing", "no age on profile"

    shown = '"%s"' % text
    lowered = text.lower()
    for word in RED_FLAG_WORDS:
        if re.search(r"(?<![a-z])%ss?(?![a-z])" % re.escape(word.lower()), lowered):
            return "unclear", "age is %s (contains \"%s\")" % (shown, word)

    numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", "", text))]
    if not numbers:
        return "unclear", "age is %s (no number)" % shown
    if all(n >= MINIMUM_AGE for n in numbers):
        return "adult", "age is %s" % shown
    if all(n < MINIMUM_AGE for n in numbers):
        return "minor", "age is %s" % shown
    return "unclear", "age is %s (mixed numbers)" % shown


def is_exempt(channel, name):
    return Bot.is_owner(name) or Bot.is_channel_op(channel, name) or name.lower() == str(Bot.botname).lower()


# ------------------------------------------------------------------ F-list API

def _api(endpoint, data):
    global _last_request
    wait = LOOKUP_DELAY_SECONDS - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.time()

    try:
        response = requests.post(API_URL + endpoint, data=data, timeout=15)
        result = response.json()
    except (requests.RequestException, ValueError) as e:
        raise LookupFailed("F-list API problem: %s" % e)
    if result.get("error"):
        raise LookupFailed(result["error"])
    return result


def infotag_id(name):
    """F-list stores profile fields by number; look the number up by name once."""
    if not _infotag_ids:
        mapping = _api("mapping-list.php", {})
        for tag in mapping.get("infotags", []):
            _infotag_ids[str(tag.get("name", "")).strip().lower()] = str(tag.get("id"))
    return _infotag_ids.get(name.lower())


def _ticket(force=False):
    try:
        return Bot.getTicket(force=force)
    except SystemExit:
        raise LookupFailed("couldn't get a login ticket")


def fetch_profile(name):
    try:
        return _api("character-data.php", {"account": Bot.username, "ticket": _ticket(), "name": name})
    except LookupFailed as e:
        # F-list stops accepting a ticket after some uses (e.g. once it's been used to log into chat).
        # Get a fresh one and try once more.
        if "ticket" not in str(e).lower():
            raise
        print("[AGE CHECK]: F-list said \"%s\", getting a new ticket and retrying." % e)
        return _api("character-data.php", {"account": Bot.username, "ticket": _ticket(force=True), "name": name})


def lookup(name, use_cache=True):
    """Returns (verdict, detail) for a character."""
    key = name.lower()
    cached = _cache.get(key)
    if use_cache and cached and time.time() - cached[0] < CACHE_MINUTES * 60:
        return cached[1], cached[2]

    try:
        profile = fetch_profile(name)
        age_id = infotag_id("Age")
        if age_id is None:
            raise LookupFailed("couldn't find the Age field in F-list's field list")
    except LookupFailed as e:
        return "unclear", "couldn't check profile (%s)" % e  # not cached, so it's retried next time

    infotags = profile.get("infotags") or {}
    verdict, detail = judge_age(infotags.get(age_id, ""))

    # An adult age with a childlike "Apparent Age" is worth a human look.
    apparent_id = infotag_id("Apparent Age")
    if verdict == "adult" and apparent_id and infotags.get(apparent_id):
        apparent_verdict, _ = judge_age(infotags[apparent_id])
        if apparent_verdict != "adult":
            verdict = "unclear"
            detail += ', but apparent age is "%s"' % str(infotags[apparent_id]).strip()

    _cache[key] = (time.time(), verdict, detail)
    return verdict, detail


# ------------------------------------------------------------------ acting

def check_people(channel, names, joined):
    findings = []
    checked = 0
    for name in names:
        if not name or is_exempt(channel, name):
            continue
        checked += 1
        verdict, detail = lookup(name)
        print("[AGE CHECK]: %s in %s: %s (%s)" % (name, channel, verdict, detail))

        if verdict == "adult":
            continue
        if verdict == "minor":
            if is_exempt(channel, name):  # op list may have arrived while we were looking
                continue
            if ENFORCE:
                Bot.send_out(Bot.Message(code="CKU", json={"channel": channel, "character": name}))
                findings.append("Kicked %s: %s" % (name, detail))
            else:
                findings.append("Would kick %s: %s" % (name, detail))
        else:
            findings.append("Check %s: %s" % (name, detail))

    if not findings:
        return
    if joined:
        header = "[age check%s] Someone joined %s:" % ("" if ENFORCE else ", dry run", channel)
    else:
        header = "[age check%s] Checked %d people in %s. Needs your attention:" % ("" if ENFORCE else ", dry run", checked, channel)
    notify_owners("\n".join([header] + ["- " + f for f in findings]))


def notify_owners(text):
    print(text)
    for owner in Bot.owners:
        Bot.send_out(Bot.Message(code="PRI", json={"recipient": owner, "message": text}))


def manual_check(msg):
    sender = msg.json["character"]
    if not Bot.is_owner(sender):
        print("[AGE CHECK]: Ignored !agecheck from %s (not an owner)" % sender)
        return
    name = msg.json["message"].partition(" ")[2].strip()
    if not name:
        Bot.reply(msg, "Usage: !agecheck Character Name")
        return
    verdict, detail = lookup(name, use_cache=False)
    action = {"adult": "OK", "minor": "would be kicked", "missing": "would ping owners", "unclear": "would ping owners"}[verdict]
    Bot.reply(msg, "%s: %s, %s." % (name, detail, action))
