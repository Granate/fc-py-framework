from BotState import Bot

# Owner-only moderation commands. The bot must be a channel operator (moderator) in the room.
#
#   !kick Name               - kick someone from the room
#   !timeout Name 30         - time someone out for 30 minutes (1-90)
#   !desc New description    - set the room description
#
# Use them in the room, or in a PM to the bot if it's only in one room.
# Names can contain spaces ("!timeout Some Name 10").

HasHelpInfo = False
OwnerCommands = ["!kick", "!timeout", "!desc"]

MAX_TIMEOUT_MINUTES = 90  # F-list's limit


def predicate(msg):
    return msg.code in ("PRI", "MSG") and any(Bot.proper_command(msg.json.get("message", ""), c) for c in OwnerCommands)


def handler(msg_pipe):
    msg = msg_pipe.get()
    sender = msg.json["character"]
    command, _, args = msg.json["message"].partition(" ")
    args = args.strip()

    if not Bot.is_owner(sender):
        print("[MODERATION]: Ignored %s from %s (not listed in \"owners\" in bot_credentials.txt)" % (command, sender))
        return

    channel = target_channel(msg)
    if channel is None:
        if not Bot.room_codes:
            Bot.reply(msg, "I'm not set to join any rooms, so there's nowhere to moderate.")
        else:
            Bot.reply(msg, "I'm in more than one room, so use %s in the room you mean." % command)
        return

    if command == "!kick":
        kick(msg, channel, args)
    elif command == "!timeout":
        timeout(msg, channel, args)
    elif command == "!desc":
        set_description(msg, channel, args)


# Commands used in a room act on that room. In a PM, they act on the bot's room if it only has one.
def target_channel(msg):
    if msg.code == "MSG":
        return msg.json["channel"]
    if len(Bot.room_codes) == 1:
        return Bot.room_codes[0]
    return None


def kick(msg, channel, name):
    if not name:
        Bot.reply(msg, "Usage: !kick Name")
        return
    Bot.send_out(Bot.Message(code="CKU", json={"channel": channel, "character": name}))
    Bot.reply(msg, "Kicking %s from %s." % (name, channel))


def timeout(msg, channel, args):
    name, _, minutes = args.rpartition(" ")
    if not name.strip() or not minutes.isdigit():
        Bot.reply(msg, "Usage: !timeout Name minutes (e.g. !timeout Some Name 30)")
        return
    minutes = int(minutes)
    if not 1 <= minutes <= MAX_TIMEOUT_MINUTES:
        Bot.reply(msg, "Timeouts can be 1 to %d minutes." % MAX_TIMEOUT_MINUTES)
        return
    name = name.strip()
    Bot.send_out(Bot.Message(code="CTU", json={"channel": channel, "character": name, "length": minutes}))
    Bot.reply(msg, "Timing out %s in %s for %d minutes." % (name, channel, minutes))


def set_description(msg, channel, text):
    if not text:
        Bot.reply(msg, "Usage: !desc New room description")
        return
    Bot.send_out(Bot.Message(code="CDS", json={"channel": channel, "description": text}))
    Bot.reply(msg, "Updated the description of %s." % channel)
