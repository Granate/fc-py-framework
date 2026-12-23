from BotState import Bot

# Joins the room(s) set in "room_code" in bot_credentials.txt after logging in, and sets the bot's status.
# "room_code" can be one channel code ("ADH-...") or a list of them. If it's empty, the bot doesn't join any rooms.

login_status = "Use !help to get commands"
HasHelpInfo = False


def handler(msg_pipe):
    msg = msg_pipe.get()

    for room in Bot.room_codes:
        Bot.send_out(Bot.Message(code="JCH", json={"channel": room}))
    Bot.send_out(Bot.Message(code="STA", json={"character": Bot.botname, "status":"online", "statusmsg":login_status}))


def predicate(msg):
    return msg.code == "IDN"
