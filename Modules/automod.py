from BotState import Bot
from collections import defaultdict, deque
import re
import time

# Automatic moderation for the room(s) in "room_code".
#
# It never acts on owners, channel ops, or the bot itself.
#
# SAFETY: ENFORCE starts as False ("dry run"). In dry run the bot doesn't warn or time out anyone;
# it just tells you what it WOULD have done (console + a PM to owners). Watch that for a while,
# and once you trust it, set ENFORCE = True and use !reload.

# ------------------------------------------------------------------ settings (edit, then !reload)

ENFORCE = False

# Flood protection: this many messages within this many seconds = timeout.
FLOOD_MAX_MESSAGES = 6
FLOOD_WINDOW_SECONDS = 8

# Content rules. Each break is a "strike": the first gets a warning in the room,
# reaching STRIKES_BEFORE_TIMEOUT (within STRIKE_MEMORY_MINUTES) gets a timeout.
BANNED_WORDS = []        # e.g. ["badword", "another phrase"]  (case-insensitive, whole words)
BLOCK_LINKS = False      # True = posting links counts as a strike
STRIKES_BEFORE_TIMEOUT = 2
STRIKE_MEMORY_MINUTES = 30

TIMEOUT_MINUTES = 5

# In dry run, PM owners about the same person at most once per this many seconds (avoids PM spam).
DRY_RUN_NOTIFY_COOLDOWN_SECONDS = 60

# ------------------------------------------------------------------

HasHelpInfo = False

LINK_PATTERN = re.compile(r"(https?://|www\.|\[url)", re.IGNORECASE)

# Per (channel, character) state. Resets on !reload, which is fine.
recent_messages = defaultdict(deque)  # message timestamps, for flood detection
strikes = defaultdict(list)           # strike timestamps
last_notified = {}                    # last dry-run PM time


def predicate(msg):
    return msg.code == "MSG" and Bot.is_room(msg.json.get("channel", ""))


def handler(msg_pipe):
    check(msg_pipe.get(), time.time())


def check(msg, now):
    channel = msg.json["channel"]
    name = msg.json["character"]
    text = msg.json.get("message", "")

    if is_exempt(channel, name):
        return
    key = (channel.lower(), name.lower())

    # Flood protection
    times = recent_messages[key]
    times.append(now)
    while times and now - times[0] > FLOOD_WINDOW_SECONDS:
        times.popleft()
    if len(times) >= FLOOD_MAX_MESSAGES:
        times.clear()
        give_timeout(channel, name, "flooding the room", key, now)
        return

    # Content rules
    reason = rule_broken(text)
    if reason is None:
        return
    recent = [t for t in strikes[key] if now - t < STRIKE_MEMORY_MINUTES * 60]
    recent.append(now)
    strikes[key] = recent
    if len(recent) >= STRIKES_BEFORE_TIMEOUT:
        strikes[key] = []
        give_timeout(channel, name, reason, key, now)
    else:
        give_warning(channel, name, reason, key, now)


def is_exempt(channel, name):
    return Bot.is_owner(name) or Bot.is_channel_op(channel, name) or name.lower() == str(Bot.botname).lower()


def rule_broken(text):
    if BLOCK_LINKS and LINK_PATTERN.search(text):
        return "posting links"
    for word in BANNED_WORDS:
        if re.search(r"(?<!\w)%s(?!\w)" % re.escape(word), text, re.IGNORECASE):
            return "using a banned word"
    return None


def give_warning(channel, name, reason, key, now):
    if not ENFORCE:
        dry_run("warn %s in %s for %s" % (name, channel, reason), key, now)
        return
    print("[AUTOMOD]: Warning %s in %s for %s" % (name, channel, reason))
    Bot.send_out(Bot.Message(code="MSG", json={
        "channel": channel,
        "message": "%s, please stop %s. Next time is a %d minute timeout." % (name, reason, TIMEOUT_MINUTES),
    }))


def give_timeout(channel, name, reason, key, now):
    if not ENFORCE:
        dry_run("time out %s in %s for %d minutes for %s" % (name, channel, TIMEOUT_MINUTES, reason), key, now)
        return
    print("[AUTOMOD]: Timing out %s in %s for %d minutes for %s" % (name, channel, TIMEOUT_MINUTES, reason))
    Bot.send_out(Bot.Message(code="CTU", json={"channel": channel, "character": name, "length": TIMEOUT_MINUTES}))


def dry_run(action, key, now):
    print("[AUTOMOD DRY RUN]: Would %s" % action)
    if now - last_notified.get(key, float("-inf")) < DRY_RUN_NOTIFY_COOLDOWN_SECONDS:
        return
    last_notified[key] = now
    for owner in Bot.owners:
        Bot.send_out(Bot.Message(code="PRI", json={"recipient": owner, "message": "[automod dry run] Would %s." % action}))
