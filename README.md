# F-List Bot Framework

A Python framework for building bots for F-Chat, F-List's chat. The framework handles the connection, logging in, rate limiting, and staying online. You write small **modules** that react to chat messages.

It comes with ready-to-use modules for owner commands, room moderation, automatic moderation, and checking profile ages.

## Before you start

- You'll need to know some Python.
- **Read F-List's bot rules first:** <https://wiki.f-list.net/F-Chat_Protocol#Bots>. Your bot has to follow them, including anything you add.
- Useful references:
  - [F-Chat protocol overview](https://wiki.f-list.net/F-Chat_Protocol)
  - [Client commands](https://wiki.f-list.net/F-Chat_Client_Commands) (what your bot can send)
  - [Server commands](https://wiki.f-list.net/F-Chat_Server_Commands) (what your bot receives)
  - [Community API docs](https://toys.in.newtsin.space/api-docs/) (excellent, more detailed reference)

## Setup

1. **Install Python 3** and download this repository.
2. **Install the dependencies** from the bot's folder:
   ```
   pip install -r requirements.txt
   ```
3. **Create your credentials file.** Copy `bot_credentials.example.txt` to `bot_credentials.txt` and fill it in:

   | Field | What to put |
   |---|---|
   | `username` | Your F-List account name |
   | `password` | Your F-List account password |
   | `bot_name` | The character the bot logs in as |
   | `bot_user_agent_name` | A name F-List staff can identify your bot by, e.g. `"MyBot for My Room"`. Users never see it. |
   | `bot_version` | Your bot's version, e.g. `"1.0.0"` |
   | `room_code` | *Optional.* The room to join after logging in, e.g. `"ADH-0123456789abcdef0123"`, or a list of rooms. Leave empty to join none. |
   | `owners` | *Optional.* Characters allowed to use owner commands, e.g. `["Your Character"]` |

   `bot_credentials.txt` holds your password, so keep it private. It's listed in `.gitignore`, so it won't be committed.

4. **Start the bot:**
   ```
   python bot.py
   ```
   On Windows, use `py` instead of `python` if `python` isn't recognised.

Once it's online, send the bot a private message saying `!help` to see its commands.

## Included modules

**Always useful**

| Module | What it does |
|---|---|
| [pin_responder.py](Modules/pin_responder.py) | Answers F-List's keep-alive pings. **Required**: without it the bot gets disconnected. |
| [login_to_room.py](Modules/login_to_room.py) | Joins the room(s) in `room_code` after logging in and sets the bot's status message. |
| [help_command.py](Modules/help_command.py) | `!help` lists the bot's commands. Owners also see the owner-only ones. |
| [simple_echo_command.py](Modules/simple_echo_command.py) | `!echo text` repeats your text back. A good small example to learn from. |
| [print_to_console.py](Modules/print_to_console.py) | Prints incoming chat to the console. |
| [chat_write_to_logfile.py](Modules/chat_write_to_logfile.py) | Saves room messages and private messages to log files in `logs/`. |

**For owners** (only characters listed in `owners` can use these)

| Module | Commands |
|---|---|
| [owner_commands.py](Modules/owner_commands.py) | `!status` shows uptime, running modules, any that crashed, and whether the bot is a moderator in each room. `!reload` reloads every module from disk without restarting, so you can edit a module and try it straight away. |
| [moderation_commands.py](Modules/moderation_commands.py) | `!kick Name`, `!timeout Name 30` (1–90 minutes), and `!desc New description`. Use them in the room, or by private message if the bot is only in one room. |

**Automatic moderation** (the bot must be a moderator, or "channel op", in the room)

| Module | What it does |
|---|---|
| [automod.py](Modules/automod.py) | Times out people who flood the room. Optionally warns about banned words and links, then times out anyone who keeps going. |
| [age_check.py](Modules/age_check.py) | Checks the Age field on the profile of everyone in the room and everyone who joins. Kicks characters clearly under 18. Sends owners a private message about missing, vague, or worrying ages so a person can take a look. `!agecheck Name` checks one character on demand. |

Both automatic modules:
- never act on owners, room moderators, or the bot itself
- **start in dry-run mode**: instead of acting, they send owners a private message saying what they *would* have done

Once you trust their decisions, set `ENFORCE = True` at the top of the file and send `!reload`. All of their settings are at the top of each file.

## Writing your own module

Every `.py` file in the [Modules](Modules) folder is loaded automatically when the bot starts and whenever an owner sends `!reload`. Subfolders are included.

### How it works

The bot receives every message from the F-Chat server and offers it to each module in turn:

1. The module's **`predicate(msg)`** decides whether it wants this message, returning `True` or `False`.
2. If it does, the message is placed in that module's queue, and its **`handler(msg_queue)`** picks it up and acts on it.

Each module runs in its own thread, so a slow module doesn't hold up the others.

### A complete example

Save this as `Modules/ping_command.py`, then send `!reload` (or restart the bot):

```python
from BotState import Bot

HasHelpInfo = True               # list this command in !help
command_name = "!ping"
command_description = "Check that the bot is awake."

def predicate(msg):
    # Only private messages or room messages that start with !ping
    return msg.code in ("PRI", "MSG") and Bot.proper_command(msg.json["message"], "!ping")

def handler(msg_queue):
    msg = msg_queue.get()        # wait for the next message meant for this module
    Bot.reply(msg, "Pong!")      # answer in the same private message or room
```

### What every module needs

| Item | Purpose |
|---|---|
| `HasHelpInfo` | `True` if `!help` should list this module's command, otherwise `False`. |
| `command_name`, `command_description` | Required when `HasHelpInfo = True`. |
| `predicate(msg)` | Returns `True` for the messages this module wants. It must return `True` or `False`, never `None`. |
| `handler(msg_queue)` | Gets a message with `msg_queue.get()` and acts on it. It runs again for every message. |

If something is missing, the bot names the module and refuses to start. On `!reload`, it keeps the old modules running instead.

### Messages

Every F-Chat message is a three-letter code followed by JSON:

```
PRI {"character": "Moo", "message": "Hello!"}
```

Modules receive this as a `Message` object:

- `msg.code` is the code, e.g. `"PRI"` (a private message) or `"MSG"` (a room message)
- `msg.json` is the data as a dictionary, e.g. `msg.json["character"]` and `msg.json["message"]`

To send something, create a `Message` and pass it to `Bot.send_out`:

```python
Bot.send_out(Bot.Message(code="MSG", json={"channel": "ADH-...", "message": "Hello, room!"}))
```

See the [server commands](https://wiki.f-list.net/F-Chat_Server_Commands) for what each received code contains, and the [client commands](https://wiki.f-list.net/F-Chat_Client_Commands) for what you can send.

### The `Bot` helper

`from BotState import Bot` gives your module access to the running bot. The most useful parts:

| Helper | What it does |
|---|---|
| `Bot.send_out(message)` | Sends a message. Messages go out at most once per second, as F-List requires. |
| `Bot.reply(msg, "text")` | Replies in the same place `msg` came from: a private message or a room. |
| `Bot.proper_command(text, "!cmd")` | True if `text` is the command `!cmd`, either on its own or followed by a space. |
| `Bot.is_owner(name)` | True if `name` is listed in `owners`. |
| `Bot.is_room(channel)` | True if `channel` is one of your `room_code` rooms. |
| `Bot.is_channel_op(channel, name)` | True if `name` is a moderator in `channel`. |
| `Bot.getTicket()` | Gets an F-List API ticket for calling the [JSON API](https://wiki.f-list.net/Json_endpoints) yourself. `Bot.getTicket(force=True)` gets a fresh one if F-List says the old one is invalid. |
| `Bot.botname`, `Bot.owners`, `Bot.room_codes` | Values from `bot_credentials.txt`. |

### Owner-only commands

Check the sender in your handler, and list the command in `OwnerCommands` so `!help` shows it to owners and nobody else:

```python
OwnerCommands = ["!secret"]

def handler(msg_queue):
    msg = msg_queue.get()
    if not Bot.is_owner(msg.json["character"]):
        return
    Bot.reply(msg, "Only owners see this.")
```

## Running the tests

```
pip install -r requirements-dev.txt
python -m pytest
```

The tests never connect to F-List. Some checks are skipped, with a note explaining why, if your own copy isn't fully set up yet (no credentials, room, or owners).

## FAQ

**Does the bot follow F-List's bot rules?**
The framework does: it sends at most one message per second, answers keep-alive pings, and reconnects with increasing waits (up to 30 seconds between attempts) if the connection drops. It stops when the server sends a serious error, such as a ban, a kick, or the character logging in somewhere else. Anything you add in your own modules is your responsibility.

**What happens if my module crashes?**
The bot keeps running. The crashed module is stopped and the error is written to `error.log` and shown in the console. `!status` lists it under "Not running". Fix the file and send `!reload` to bring it back.

**Do I need to restart after changing a module?**
No, `!reload` is enough. You only need to restart after changing `bot.py` or `bot_credentials.txt`.

**How do I stop a module from inside itself?**
Call `exit()` in its handler. Only that module stops; the rest of the bot carries on.

## AI disclosure

Much of the work in this fork was written with the help of an AI assistant (Claude, by Anthropic), directed and reviewed by the maintainer. That includes the moderation, automod, and age-check modules, the owner commands, the bug fixes, the test suite, and this README. The original framework was written before these changes and isn't covered by this note.

The changes have been checked with the included tests and tried out in a live test room, but AI-written code can still contain mistakes. Please review it yourself before relying on it, especially the modules that kick or time out people. That's why they start in dry-run mode.
