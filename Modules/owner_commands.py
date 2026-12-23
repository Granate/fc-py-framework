from BotState import Bot
import time

# Owner-only commands for running the bot:
#   !status  - uptime, running modules, and any modules that crashed or failed to load
#   !reload  - reload every module in Modules/ from disk without restarting the bot
#
# Only characters listed in "owners" in bot_credentials.txt can use these, e.g.
#   "owners": ["Your Character Name"]
# They work in PMs to the bot and in channels the bot is in.

HasHelpInfo = False  # Owner-only, so keep them out of the public !help list...
OwnerCommands = ["!status", "!reload"]  # ...but !help shows these to owners.


def predicate(msg):
    return msg.code in ("PRI", "MSG") and any(Bot.proper_command(msg.json.get("message", ""), c) for c in OwnerCommands)


def handler(msg_pipe):
    msg = msg_pipe.get()
    sender = msg.json["character"]
    command = msg.json["message"].split()[0]

    if not Bot.is_owner(sender):
        # Stay quiet in chat; just note it on the console so you know why nothing happened.
        print("[OWNER COMMANDS]: Ignored %s from %s (not listed in \"owners\" in bot_credentials.txt)" % (command, sender))
        return

    if command == "!reload":
        reload(msg)
    else:
        status(msg)


def reload(msg):
    try:
        loaded, errors = Bot.reload_modules()
    except Bot.InvalidModuleError as e:
        Bot.reply(msg, "Reload failed, so the old modules are still running.\n%s" % e)
        return

    text = "Reloaded %d modules: %s" % (len(loaded), ", ".join(loaded))
    if errors:
        text += "\nFailed to load: " + "; ".join("%s (%s)" % err for err in errors)
    Bot.reply(msg, text)


def status(msg):
    running, problems = Bot.dispatcher.status()

    lines = [
        "Online for %s" % format_duration(time.time() - Bot.start_time),
        "Running modules (%d): %s" % (len(running), ", ".join(running) or "none"),
    ]
    if Bot.room_codes:
        rooms = ["%s (%s)" % (room, "op" if Bot.is_channel_op(room, Bot.botname) else "not op") for room in Bot.room_codes]
        lines.append("Rooms: %s" % ", ".join(rooms))
    if problems:
        lines.append("Not running (%d): %s" % (len(problems), "; ".join("%s (%s)" % p for p in problems)))
    lines.append("Messages waiting to send: %d" % Bot.out_q.qsize())

    Bot.reply(msg, "\n".join(lines))


def format_duration(seconds):
    seconds = int(seconds)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = [(days, "d"), (hours, "h"), (minutes, "m")]
    text = " ".join("%d%s" % (n, unit) for n, unit in parts if n)
    return (text + " %ds" % seconds).strip()
