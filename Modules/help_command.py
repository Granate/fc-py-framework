from BotState import Bot

HasHelpInfo = True
command_name = "!help"
command_description = ""

def handler(msg_pipe):
    msg = msg_pipe.get()
    
    cmds = []
    owner_cmds = []
    for item in list(Bot.dispatcher.threadpool):
        if item.isPublicFacingCommand:
            cmds.append(item.cmdname)
        owner_cmds.extend(item.owner_commands)

    text = "Currently loaded commands: [ %s ]" % ", ".join(cmds)

    # Owner-only commands are only listed for owners.
    if owner_cmds and Bot.is_owner(msg.json["character"]):
        text += "\nOwner only: [ %s ]" % ", ".join(owner_cmds)

    Bot.reply(msg, text)
    
    
def predicate(msg):
    return (msg.code == "MSG" or msg.code == "PRI") and Bot.proper_command(msg.json["message"], "!help")