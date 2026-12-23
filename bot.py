from time import sleep
from random import random
import requests
from lomond import WebSocket
from lomond.persist import persist
from multiprocessing import Lock
import json as jsonlib
import time
import multiprocessing as mp
import threading
import traceback
import socket
import os
import signal
import queue
import datetime
import pathlib
import sys
import importlib.util

# Everything is resolved relative to this file, so the bot works no matter which folder you start it from.
BOT_DIR = pathlib.Path(os.path.abspath(__file__)).parent
MODULES_DIR = BOT_DIR / "Modules"
sys.path.insert(0, str(MODULES_DIR))

chat_url = 'wss://chat.f-list.net/chat2'

REQUIRED_CREDENTIALS = ["username", "password", "bot_name", "bot_user_agent_name", "bot_version"]

# These are filled in by load_credentials() when the bot starts.
username = ""
password = ""
botname = ""
cname = ""
cversion = ""

# Characters allowed to use owner-only commands like !reload. Set "owners" in bot_credentials.txt.
owners = []

# Channels the bot joins after logging in. Set "room_code" in bot_credentials.txt (one code or a list).
room_codes = []

# When the bot started (reset when main() runs). Used by !status.
start_time = time.time()

# Ticket cache used by getTicket()
ticket = ""
tickettime = 0
ticketlock = Lock()


# Turns an optional credentials value that can be one string or a list of strings into a clean list.
def _string_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [str(item).strip() for item in value if str(item).strip() != ""]


def load_credentials(path=BOT_DIR / "bot_credentials.txt"):
    global username, password, botname, cname, cversion

    path = pathlib.Path(path)
    if not path.exists():
        print("Could not find %s.\nCopy bot_credentials.example.txt to bot_credentials.txt and fill it in." % path.name)
        exit()
    
    creds = jsonlib.loads(open(path, "r", encoding="utf-8").read())

    missing = [key for key in REQUIRED_CREDENTIALS if str(creds.get(key, "")).strip() == ""]
    if missing:
        print("You have not specified all the required info in bot_credentials.txt (missing: %s)" % ", ".join(missing))
        exit()

    username = creds['username']
    password = creds['password']
    botname = creds['bot_name']
    cname = creds["bot_user_agent_name"]
    cversion = creds["bot_version"]
    
    # Optional: a character name or list of names allowed to use owner-only commands.
    owners[:] = _string_list(creds.get("owners"))
    
    # Optional: a channel code (e.g. "ADH-...") or list of codes to join after logging in.
    room_codes[:] = _string_list(creds.get("room_code"))
    return creds


# You must press enter occasionally or the script will never unpause.
# It will process things in-order from the time of when it paused though.
# This function disables that on Windows.
# https://stackoverflow.com/questions/73486528/python-script-pausing-in-cmd
def setup_windows_console():
    if os.name == 'posix':
        return

    import win32console as con

    ENABLE_EXTENDED_FLAGS = 0x0080
    ENABLE_QUICK_EDIT_MODE = 0x0040

    h = con.GetStdHandle(con.STD_INPUT_HANDLE)
    oldMode = h.GetConsoleMode()

    # Restore old console mode on CTRL-C
    def handler(signum, frame):
        h.SetConsoleMode(oldMode)
        exit()

    signal.signal(signal.SIGINT, handler)

    # Modify console mode to disable quick edit mode
    h.SetConsoleMode((oldMode | ENABLE_EXTENDED_FLAGS) & ~ENABLE_QUICK_EDIT_MODE)

########################################################################################



######################################################################################### UTILITIES #########################################################################################

# Get an F-list API ticket. Tickets are reused for up to 25 minutes.
# Pass force=True to get a brand new one (e.g. when F-list says "Invalid ticket.").
def getTicket(force=False):
    global ticketlock
    global ticket
    global tickettime

    with ticketlock:
        # 25 mins in seconds
        if not force and time.time() - tickettime < 1500 and ticket != "":
            return ticket
        
    request_body = {'account': username, 'password': password, 'no_characters': 'true', 'no_bookmarks': 'true', 'no_friends': 'true'}
    response = requests.post('https://www.f-list.net/json/getApiTicket.php', data=request_body)
    
    try:
        new_ticket = response.json()['ticket']
    except Exception:
        print("Could not get a login ticket from F-list. Response was:")
        print(response.text)
        exit()

    with ticketlock:
        ticket = new_ticket
        tickettime = time.time()

    return new_ticket
    
def handleFatalErrMessage(message):
    if message.code == "ERR":
        print("FATAL, F-LIST SERVERS ARE KICKING US FOR SOME REASON")
        print("EVENT TEXT BELOW")
        print(message.raw)
        
        print("COMMON ERRORS ARE:")
        print("""
                2: The server is full and not able to accept additional connections at this time.
                9: The user is banned.
                30: The user is already connecting from too many clients at this time.
                31: The character is logging in from another location and this connection is being terminated.
                33: Invalid authentication method used.
                39: The user is being timed out from the server.
                40: The user is being kicked from the server.
                """)
        exit()
        
class Message():
    def __init__(self, code=None, raw=None, json=None):
        if json is None:
            json = {}  # A fresh dict per message, so modules editing msg.json can't affect other messages.
        try:
            self.raw = raw
            self.code = code if code != None else raw[:3].strip()
            self.json = json

            if raw != None and len(raw) > 3 and json == {}:
                self.json = jsonlib.loads(raw[3:])
            if raw != None and len(raw) < 3:
                if len(raw) < 3:
                    raise Exception("I have received a message that was too small as per the normal message format.\nMessage: %s" % raw)
                
            if self.code == "ERR" and self.json['number'] in [2, 9, 30, 31, 33, 39, 40]:
                handleFatalErrMessage(self)
     
        except Exception as e:
            print("I FAILED TRYING TO CONVERT A RAW MESSAGE")
            print("Message below:")
            print(raw)
            print("Stacktrace:")
            print(traceback.print_exc())
            exit()
            
    def getstring(self):
        return f"{self.code} {jsonlib.dumps(self.json)}"
        
    def __repr__(self):
        return f"<MSG Object [CODE: {self.code}, TEXT: {self.raw}]>"
        
    def __str__(self):
        return f"{self.code} {jsonlib.dumps(self.json)}"
        
def send_out(msg): # Should only be called by bot
    global out_q
    out_q.put(msg)    

# Reply to a PRI (private message) or MSG (channel message) in the same place it came from.
def reply(msg, text):
    if msg.code == "PRI":
        send_out(Message(code="PRI", json={"recipient": msg.json["character"], "message": text}))
    else:
        send_out(Message(code="MSG", json={"channel": msg.json["channel"], "message": text}))

# Is this character allowed to use owner-only commands? (Case-insensitive, set via "owners" in bot_credentials.txt.)
def is_owner(character):
    return str(character).strip().lower() in [str(o).strip().lower() for o in owners]

# Is this one of the rooms set in "room_code" in bot_credentials.txt? (Case-insensitive.)
def is_room(channel):
    return str(channel).strip().lower() in [r.lower() for r in room_codes]


# Channel operators (moderators) per channel, kept up to date from what the server tells us.
# Lives here (not in a module) so it survives !reload.
# Keys are lowercased channel codes; values are sets of lowercased character names.
channel_ops = {}

def track_channel_state(msg):
    channel = str(msg.json.get("channel", "")).lower()
    if msg.code == "COL":    # Full op list, sent when we join a channel. The first entry is the owner (may be blank).
        channel_ops[channel] = {str(name).lower() for name in msg.json.get("oplist", []) if name}
    elif msg.code == "COA":  # Someone was made an op
        channel_ops.setdefault(channel, set()).add(str(msg.json.get("character", "")).lower())
    elif msg.code == "COR":  # Someone lost op
        channel_ops.get(channel, set()).discard(str(msg.json.get("character", "")).lower())

def is_channel_op(channel, character):
    return str(character).strip().lower() in channel_ops.get(str(channel).strip().lower(), set())
            
            
# Test: Does it look like the user tried to type the command 'cmd' properly? 
# This verifies that their message should be: "cmd [parameters]" etc, where cmd can be, say, "!echo" or "!print" or "!slap"
def proper_command(msg, cmd):
        if msg.startswith(cmd):
            if len(msg) == len(cmd):
                return True
            elif msg[len(cmd)] == " ":
                return True
        return False
    
    
######################################################################################### UTILITIES #########################################################################################
        
def recv_thread(connection, event_q):
    # All websocket events (chat protocol 'text' events and socket-level events like 'ready')
    # go into one queue so the main loop can block on it and they stay in order.
    for event in persist(connection, max_wait=30):
        event_q.put(event)
            
            
# The bot hosts a socket for LOCAL DATA INPUT that can be utilized via the bot-input.py script provided.
def input_server(input_q):
    # get the hostname
    host = socket.gethostname()
    port = 5000  # initiate port no above 1024

    server_socket = socket.socket()  # get instance
    # look closely. The bind() function takes tuple as argument
    server_socket.bind((host, port))  # bind host address and port together

    # configure how many client the server can listen simultaneously
    server_socket.listen()
    conn, address = server_socket.accept()  # accept new connection
    print("Connection from: " + str(address))
    
    while True:
        # receive data stream. it won't accept data packet greater than 1024 bytes
        try:
            data = conn.recv(1024 * 4).decode()
            if data:
                print("[INPUT SOCKET]: " + str(data))
                send_out(Message(raw=data))
            else:
                conn.close()
                conn, address = server_socket.accept()
                print("Connection from: " + str(address))
            
        except:
            conn.close()
            conn, address = server_socket.accept()
            # Should only be from your localhost IP...
            print("Connection from: " + str(address))
    
# Our thread for sending messages. This makes sure we don't send messages faster than once a second and acts as our output queue.
def send_thread(connection, out_q):
    lastmsg = time.time()
    while True:
        msg = out_q.get()  # Blocks until there is something to send.

        if msg.json != {}:
            if "message" in msg.json.keys():
                if len(msg.json["message"]) >= 4096 and msg.code != "PRI":
                    print("[SEND ERROR]: Did not send message because it was too long.\nMessage text:\n%s[SEND ERROR ABOVE]" % msg.json["message"])
                    continue
                elif msg.code == "PRI":
                    if len(msg.json["message"]) >= 49000:
                        print("[SEND ERROR]: Did not send message because it was too long.\nMessage text:\n%s[SEND ERROR ABOVE]" % msg.json["message"])
                        continue

        # Rate limit: no more than one message every ~1 second.
        wait = 1.05 - (time.time() - lastmsg)
        if wait > 0:
            sleep(wait)

        print(f"[SENDING]: {msg}")
        connection.send_text(str(msg))
        lastmsg = time.time()

# Raised inside a module's handler when the bot is shutting that module down (e.g. on !reload or after a crash).
# It's a BaseException so a module's own "except Exception:" blocks don't accidentally swallow it.
class ModuleStopped(BaseException):
    pass

_STOP = object()

# The queue a module's handler reads from. Works like a normal queue, but can be told to stop,
# which wakes the module's thread up and lets it exit instead of waiting forever.
class ModuleQueue(queue.Queue):
    def get(self, block=True, timeout=None):
        item = super().get(block, timeout)
        if item is _STOP:
            super().put(_STOP)  # Leave it in place so any later get() also stops.
            raise ModuleStopped()
        return item
    
    def stop(self):
        self.put(_STOP)

# Not for use by others, should only be used internally by the bot dispatcher.
class Module():
    def __init__(self, module, interestFunc, inp_q, moduleTimeout=0, inputs_for_module=(), isPublicFacingCommand=False, cmdname="", cmd_desc=""):
        # inputs_for_module is thusfar unused and merely a thought project for now.
        self.module = module
        self.name = module.__module__
        self.error = None  # Set to a short description if the module crashes.
        self.deathflag = threading.Event()
        self.moduleThread = threading.Thread(target=self._run, args=(inputs_for_module,))
        self.moduleThread.daemon = True
        
        self.interestFunc = interestFunc
        self.inp_q = inp_q
        self.moduleTimeout = moduleTimeout
        self.isPublicFacingCommand = isPublicFacingCommand
        self.cmdname = cmdname
        self.cmd_desc = cmd_desc
        self.owner_commands = []  # Owner-only commands this module handles (shown in !help to owners only).
        
        self.startTime = 0
    
    def _run(self, inputs_for_module):
        while True:
            try:
                try:
                    self.module(self.inp_q, *inputs_for_module)
                except queue.Empty:
                    if self.deathflag.is_set():
                        return
            except ModuleStopped:
                return
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
                errorstr = "%s\nI have encountered some sort of error in module: %s\n ERROR:\n%s\n\n\nThis module (%s) will exit and not restart again until the bot is restarted (or !reload is used).\n\n%s" % \
                            (ERRORBLOCK, \
                            self.name, \
                            ''.join(traceback.format_exception(None, e, e.__traceback__)), \
                            self.name, \
                            ERRORBLOCK)
                print(errorstr)
                open("error.log", "a").write(errorstr)
                return  # ends this module's thread only
    
    def start(self):
        if not self.is_alive() and not self.deathflag.is_set():
            self.moduleThread.start()
            self.startTime = time.time()
    
    def stop(self):
        self.deathflag.set()
        self.inp_q.stop()
        
    def is_alive(self):
        return self.moduleThread.is_alive()
        
    def __repr__(self):
        return (f"<Module: {self.name}, moduleTimeout: {self.moduleTimeout}>")
    
    def __str__(self):
        return self.__repr__()

ERRORBLOCK = "############### MODULE ERROR ###############\n" * 4

class Dispatcher():
    def __init__(self):
        self.threadpool = []
        self.dropped = []       # (module name, reason) for modules removed after a problem
        self.load_errors = []   # (module name, reason) for modules that failed to import
        self.lasttick = 0
        self.started = False
        self.lock = threading.RLock()
    
    def _make_module(self, module, interestFunc, moduleTimeout=0, inputsForModule=(), isPublicFacingCommand=False, cmdname="", cmd_desc=""):
        return Module(module, interestFunc, ModuleQueue(), moduleTimeout, inputsForModule, isPublicFacingCommand, cmdname, cmd_desc)
    
    def _make_from_loaded(self, item):
        if item.HasHelpInfo:
            m = self._make_module(item.handler, item.predicate, 0, (), True, item.command_name, item.command_description)
        else:
            m = self._make_module(item.handler, item.predicate, 0, (), False)
        # Optional: a module can list owner-only commands it handles, e.g. OwnerCommands = ["!reload"]
        m.owner_commands = list(getattr(item, "OwnerCommands", []))
        return m
        
    def register_module(self, module, interestFunc, moduleTimeout=0, inputsForModule=(), isPublicFacingCommand=False, cmdname="", cmd_desc=""):
        m = self._make_module(module, interestFunc, moduleTimeout, inputsForModule, isPublicFacingCommand, cmdname, cmd_desc)
        with self.lock:
            self.threadpool.append(m)
            if self.started:
                m.start()
        return m
    
    # Swap every running module for a freshly loaded set (used at startup and by !reload).
    # Old modules stop receiving messages immediately; anything already queued for them is still handled.
    def replace_modules(self, loaded_modules, load_errors=()):
        new_pool = [self._make_from_loaded(item) for item in loaded_modules]
        with self.lock:
            old_pool = self.threadpool
            self.threadpool = new_pool
            self.dropped = []
            self.load_errors = list(load_errors)
            for m in old_pool:
                m.stop()
            if self.started:
                for m in new_pool:
                    m.start()
        
    # Boots up all modules loaded
    def start(self):
        with self.lock:
            if not self.started:
                for module in self.threadpool:
                    module.start()
                self.started = True
    
    def _drop(self, module, reason):
        print("[DISPATCHER]: Removing module %s (%s)" % (module.name, reason))
        module.stop()
        self.threadpool.remove(module)
        self.dropped.append((module.name, reason))
    
    # Running module names, and (name, reason) for every module that has stopped or failed to load.
    def status(self):
        with self.lock:
            running = [m.name for m in self.threadpool if m.is_alive() or not self.started]
            problems = [(m.name, m.error or "stopped") for m in self.threadpool if self.started and not m.is_alive()]
            return running, problems + self.dropped + self.load_errors
        
    def send(self, msg):
        if not self.started:
            self.start()
        
        with self.lock:
            # Take all chat input and throw messages to modules that are interested 
            for module in list(self.threadpool):
                
                # Remove threads/modules that have died or completed
                if not module.is_alive():
                    self._drop(module, module.error or "stopped")
                    continue
                if module.moduleTimeout != 0 and time.time() - module.startTime > module.moduleTimeout:
                    self._drop(module, "timed out")
                    continue
                
                # If the module is interested in a message type, pass it the message.
                try:
                    should_send = module.interestFunc(msg)
                    if should_send == None:
                        raise Exception("Your predicate function returned None. It should return true or false.")
                except Exception as e: 
                    errorstr = "%s\nI have encountered some sort of error in module: %s\n ERROR:\n%s\n\n\nThis module (%s) will exit and not restart again until the bot is restarted (or !reload is used).\n\n%s" % \
                                (ERRORBLOCK, \
                                module.name, \
                                ''.join(traceback.format_exception(None, e, e.__traceback__)), \
                                module.name, \
                                ERRORBLOCK)
                    print(errorstr)
                    open("error.log", "a").write(errorstr)
                    self._drop(module, "predicate error: %s: %s" % (type(e).__name__, e))
                    continue
                
                # We successfully got a returned true or false from the predicate, now send it to the handler of the module.
                if should_send:
                    module.inp_q.put(msg)


# Reload every module in Modules/ from disk without restarting the bot. Used by the !reload command.
# Returns (names of loaded modules, [(name, error)] for modules that failed to import).
# Raises InvalidModuleError if a module is malformed; in that case the old modules keep running.
def reload_modules(modules_dir=MODULES_DIR, error_log=BOT_DIR / "error.log"):
    errors = []
    loaded = load_modules(modules_dir, error_log, errors=errors)
    dispatcher.replace_modules(loaded, errors)
    return [m.__name__ for m in loaded], errors


def main():
    global connection
    global ticket
    global out_q
    global start_time
    
    start_time = time.time()
    
    # Connection
    connection = WebSocket(chat_url)
    connection.connect()
    
    # Queues
    out_q = queue.Queue()
    event_q = queue.Queue()
    input_q = queue.Queue()

    # Threads init
    # read thread
    rthread = threading.Thread(target=recv_thread, args=(connection, event_q))
    rthread.daemon = True
    
    # send thread
    sthread = threading.Thread(target=send_thread, args=(connection, out_q))
    sthread.daemon = True
    
    # thread for manual bot input (use bot-input.py) (CLUNKY)
    inputthread = threading.Thread(target=input_server, args=(input_q,))
    inputthread.daemon = True
        
    # Thread starts
    rthread.start()
    sthread.start()
    inputthread.start()
    
    global dispatcher # Allow anything that imports this bot module to access the dispatcher. This means modules can access it AND modify its state. Be careful with that.
    
    dispatcher = Dispatcher()

    load_errors = []
    try:
        imported_modules = load_modules(errors=load_errors)
    except InvalidModuleError as e:
        print(e)
        exit()
    
    dispatcher.replace_modules(imported_modules, load_errors)

    while True:
        event = event_q.get()  # Blocks until the websocket gives us something.

        # Chat protocol message
        if event.name == 'text':
            msg = Message(raw=event.text)
            track_channel_state(msg)
            dispatcher.send(msg)
            continue

        # Socket events. These aren't events sent as f-list's chat protocol. These are websocket messages.
        if event.name not in ["poll", "pong"]:
            print(f"[SOCKET MESSAGE]: {event}")

        # Send login code to chat once socket is ready.
        if event.name == 'ready':
            send_out(Message(code="IDN", json={"method":"ticket", "account":username, "ticket": getTicket(), "character":botname, "cname": cname, "cversion": cversion}))


class InvalidModuleError(Exception):
    pass


# Import all modules in ./Modules/ (except BotState.py) and check they follow the module rules from the README.
# Modules that crash while importing are logged and skipped. Modules that import but are malformed raise InvalidModuleError.
# If an "errors" list is passed in, (module name, error) is appended to it for each module that failed to import.
def load_modules(modules_dir=MODULES_DIR, error_log=BOT_DIR / "error.log", errors=None):
    modules_dir = pathlib.Path(modules_dir)
    gathered_modules_names = sorted(str(p.resolve()) for p in modules_dir.rglob("*.py") if p.name != "BotState.py")
    print(gathered_modules_names)

    imported_modules = []

    for item in gathered_modules_names:
        pathobj = pathlib.Path(item)
        modulename, modulepath = pathobj.stem, item
        try:
            spec = importlib.util.spec_from_file_location(modulename, modulepath)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[modulename] = mod
            # Compile straight from the source file instead of using __pycache__, so !reload
            # always runs what's on disk (cached bytecode can be stale after a quick edit).
            source = pathlib.Path(modulepath).read_bytes()
            exec(compile(source, modulepath, "exec"), mod.__dict__)
            imported_modules.append(mod)
        except Exception as e:
            sys.modules.pop(modulename, None)
            if errors is not None:
                errors.append((modulename, f"{type(e).__name__}: {e}"))
            errorblock = "############### MODULE ERROR ###############\n############### MODULE ERROR ###############\n############### MODULE ERROR ###############\n############### MODULE ERROR ###############\n"
                    
            errorstr = "%s\nI have encountered some sort of error in module when trying to import: %s\n ERROR:\n%s\n\n\nThis module (%s) will !!NOT BE IMPORTED!! for safety.\n\n%s" % \
                        (errorblock, \
                        modulename, \
                        ''.join(traceback.format_exception(None, e, e.__traceback__)), \
                        modulename, \
                        errorblock)
            print(errorstr)
            open(error_log, "a").write(errorstr)

    # Now we verify that they look correct if they imported alright
    for item in imported_modules:
        name = item.__name__
        
        if not callable(getattr(item, "handler", None)) or not hasattr(item.handler, "__code__"):
            raise InvalidModuleError("Your module named (\"%s\") in the Modules folder needs a top-level function defined as 'def handler(msg_pipe):'. Please check the docs." % name)
        
        if not callable(getattr(item, "predicate", None)) or not hasattr(item.predicate, "__code__"):
            raise InvalidModuleError("Your module named (\"%s\") in the Modules folder needs a top-level function defined as 'def predicate(msg):'. Please check the docs." % name)
        
        if not hasattr(item, "HasHelpInfo"):
            raise InvalidModuleError("You must specify if your module (\"%s\") has help info via setting the variable \"HasHelpInfo\" to True or False in your module's global scope." % name)
            
        if item.HasHelpInfo:
            if not hasattr(item, "command_name"):
                raise InvalidModuleError("Your module (\"%s\") sets HasHelpInfo = True, so it also needs a global variable named \"command_name\"." % name)
            if not hasattr(item, "command_description"):
                raise InvalidModuleError("Your module (\"%s\") sets HasHelpInfo = True, so it also needs a global variable named \"command_description\".\n\nNOTE: You may set command_description to an empty string, in which case the bot will report that there is no description for the command." % name)
    
    return imported_modules

            
# entry point
if __name__ == '__main__':
    os.chdir(BOT_DIR)  # Logs, error.log etc. go next to bot.py
    load_credentials()
    setup_windows_console()
    
    ticket = getTicket()
    
    main()
