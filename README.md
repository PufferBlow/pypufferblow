<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/PufferBlow/spines/main/assets/logo/pufferblow-mono/svg/pufferblow-mono-white.svg">
  <img src="https://raw.githubusercontent.com/PufferBlow/spines/main/assets/logo/pufferblow-mono/svg/pufferblow-mono-black.svg" width="120" alt="Pufferblow logo" />
</picture>

# pypufferblow

**The official Python SDK and bot framework for Pufferblow.**

</div>

---

## Overview

`pypufferblow` gives you a clean Python interface to any self-hosted Pufferblow instance. It covers everything from basic API calls to a full decorator-style bot framework for building interactive bots.

```
pip install pypufferblow
```

---

## Quick Start

```python
from pypufferblow import Client, ClientOptions

client = Client(ClientOptions(
    instance="https://chat.example.org",
    username="alice",
    password="secret",
))

client.users.sign_in()

channels = client.channels()
channels.send_message(channel_id="general", message="Hello, world!")
```

---

## Installation

```bash
pip install pypufferblow
```

Or with Poetry:

```bash
poetry add pypufferblow
```

**Requirements:** Python 3.11 or later.

---

## Client API

### Authentication

```python
client.users.sign_in()        # sign in with credentials from ClientOptions
client.users.sign_up()        # register a new account
```

### Users

```python
users = client.users()
users.update_username("new_name")
users.update_status("online")
users.update_password("new_pass")
users.list_users()
```

### Channels

```python
channels = client.channels()

channels.list_channels()
channels.send_message(channel_id, "text")
channels.send_message(channel_id, "text", attachments=["image.png"])
channels.load_messages(channel_id)
channels.mark_as_read(channel_id, message_id)
```

### Real-time WebSocket

```python
ws = client.websocket()

def on_message(msg):
    print(msg.message, msg.attachments)

ws.on_message = on_message
ws.connect()   # listens on all accessible channels
```

There is one socket: it carries every channel you can read, and the old per-channel socket
(`create_channel_websocket`) was removed with the legacy `/ws` frames.

### Commands and events (protocol v1)

The server speaks a command/event protocol on `/ws?protocol=1`: you send commands and get an
acknowledgment once the work is committed; the server pushes events. `ProtocolClient` is the async
client for it. It matches acks to commands, drops duplicate events, retries safely and catches up
after a gap or a reconnect.

```python
import asyncio

async def main():
    client.users.sign_in()
    async with client.realtime() as live:          # or ProtocolClient(token, "https://chat.example.org")
        live.watch(channel_id)                      # catch this channel up after a reconnect
        await live.create_message(channel_id, "hello")   # retried with the same nonce, never posted twice

        async for event in live.events():
            if event.name == "message.created" and event.data["content"] == "!ping":
                await live.create_message(event.channel_id, "pong")

asyncio.run(main())
```

Commands: `create_message`, `edit_message`, `delete_message`, `add_reaction`, `remove_reaction`,
`subscribe`, `unsubscribe`, `resync`. Refusals raise `ProtocolError` with a `code`
(`PERMISSION_DENIED`, `RATE_LIMITED`, ...), `retryable` and `retry_after`; `NOT_CONNECTED`,
`DISCONNECTED` and `TIMEOUT` are raised locally. Events are `EventFrame` objects (`name`, `data`,
`channel_id`, `seq`, `epoch`).

Code written for the older callback API keeps working over the new protocol:

```python
ws = client.websocket(protocol=True)       # events still arrive as WebSocketMessage
ws.on_message = on_message
ws.connect()

bot = Bot(BotOptions(..., use_protocol=True), client=client)
```

A bot account's token works as `auth_token` for `ProtocolClient`; the server limits it to its owner's privileges and its scopes. To send files, pass their paths: `create_message(channel_id, text, attachments=["notes.txt"])`.

### Federation

```python
federation = client.federation()

federation.follow_remote_account("alice@other-instance.org")
federation.send_direct_message(peer="alice@other-instance.org", message="hi")
messages = federation.load_direct_messages(peer="alice@other-instance.org")
```

### Encrypted direct messages

Direct messages and the files in them are end-to-end encrypted when the other person's app supports it, whether they are on your instance or another one.

```python
client = Client(ClientOptions(instance="https://chat.example.org", username="tides", password="...", keys_dir="./keys"))
client.users.sign_in()
federation = client.federation()
federation.register_device()    # when the program first starts: earlier messages can't be read

sent = federation.send_direct_message("alice", "Low tide at 14:10", files=["tides.pdf"])
sent["encrypted"]               # False if alice's app can't read encrypted messages yet

for message in federation.load_direct_messages("alice")["messages"]:
    if message.get("encryption") == "open":
        print(message["message"], [federation.download_file(f) for f in message["files"]])
```

- **Keep `keys_dir` between runs, and keep it private** (default `~/.pufferblow/sdk-keys`). It holds the keys that open your messages. Without it each run is a new device, and an account can have ten.
- To someone who has no keys, the message goes out unencrypted and the log says so. Pass `encrypt=True` to send it encrypted or not at all. Someone who had keys before is never written to unencrypted unless you pass `encrypt=False`.
- `encryption` is `"unverified"` when it can't be shown that the person wrote the message. Don't act on those.
- `federation.safety_number("alice")` gives the digits her app shows too. If they are the same, no one is in between.
- Files are sent as they are. Unlike the app, the SDK does not take the place or camera out of a picture.

This is for accounts that sign in. A bot with a token works in channels and has no direct messages.

### System

```python
system = client.system()
system.get_instance_info()
system.get_instance_stats()
```

---

## Async Support

Every major operation has an async equivalent:

```python
await client.users.sign_in_async()
channels = await client.channels.list_channels_async()
messages = await client.channels.load_messages_async("general")
await client.channels.send_message_async("general", "hello")
```

---

## Bot Framework

`pypufferblow` includes a decorator-style bot framework inspired by Discord.py.

### Minimal example

```python
from pypufferblow import Bot, BotOptions

bot = Bot(BotOptions(
    instance="https://chat.example.org",
    token="pbb_...",          # a bot account's token
    command_prefix="!",
))

@bot.command("ping")
def ping(ctx):
    ctx.reply("pong")

bot.run()
```

### Bot accounts

The instance owner creates a bot with `POST /api/v1/bots` (`name`, and `scopes` such as `send_messages`); the
answer shows its token once. Keep it secret.

With a token the bot can:

```python
message = ctx.reply("working...")                     # also bot.send_message(channel_id, ...)
bot.edit_message(message.channel_id, message.id, "done")
bot.delete_message(message.channel_id, message.id)
ctx.reply("the report", attachments=["report.pdf"])
```

A token only works over the live connection, so `ctx.users`, `ctx.channels` and `mark_as_read()` are not
available to such a bot, and it cannot moderate or manage channels. It never runs its handlers for its own
messages.

`BotOptions` also takes `username=` and `password=`; the bot then acts as that person.

### Channels and replies

A bot listens to every channel it can see, new ones included. To narrow that, name one channel or several by id:

```python
BotOptions(..., channels="<channel id>")
BotOptions(..., channels=["<channel id>", "<another>"])
```

This decides what the bot hears; it can still post elsewhere. With a token, naming a channel that does not exist
or that the bot may not see fails at start.

```python
ctx.reply("pong")                                  # a reply to the message
ctx.send(ctx.channel_id, "hello all")              # a plain message
bot.send_message(channel_id, "see this", reply_to=message_id)
ctx.message.reply_to_message_id                    # set when the message is itself a reply
```

### Slash commands

People pick a slash command from a list instead of typing its syntax. They need a bot token.

```python
from pypufferblow import UserId

@bot.slash("roll", description="Roll dice")
def roll(ctx, sides: int = 6):
    ctx.reply(f"You rolled {random.randint(1, sides)}", private=True)

@bot.slash()
def greet(ctx, who: UserId):
    ctx.reply(f"Hello, {ctx.author_name} says hi to user {who}")
```

The parameters after `ctx` are the options. `str`, `int`, `float`, `bool`, `UserId` and `ChannelId` work, and one with a
default may be left out. The server checks the values before the bot sees them.

`ctx.reply()` answers everyone with an ordinary message. `private=True` answers only the person who used the command;
the server keeps it, encrypted, so they still find it later. You have 15 minutes to answer. `@bot.cooldown` and `@bot.check` work as for other commands, and the
bot's `channels` decides where its commands are offered. While the bot is not running, people are told it is offline.

In the app, people type `/` in a channel to see your commands. The owner makes a bot, and gets its token, under Bots in
the control panel. Another program uses commands with `ProtocolClient`: `commands.list`, then `command.invoke`, and `interaction.replies` for the private answers they have had
in a channel.

### Lifecycle hooks

```python
@bot.startup()
def on_startup(ctx):
    print("starting up")

@bot.connect()
def on_connect(ctx):
    print("websocket connected")

@bot.started()
def on_started(ctx):
    print("bot is ready")

@bot.shutdown()
def on_shutdown(ctx):
    print("shutting down")
```

### Message filtering

```python
@bot.message(startswith="!")
def observe_commands(ctx):
    print("incoming command:", ctx.content)

@bot.message(contains="hello")
def greet(ctx):
    ctx.reply(f"Hello, {ctx.author_name}!")
```

### Typed command parameters

```python
@bot.command("ban")
def ban_user(ctx, user_id: str, delete_days: int = 0, notify: bool = True):
    ctx.reply(f"banned {user_id} (delete_days={delete_days}, notify={notify})")

@bot.command("say")
def say(ctx, *parts: str):
    ctx.reply(" ".join(parts))
```

### Command groups

```python
admin = bot.group("admin", aliases=("mod",))

@admin.command("ban")
def ban(ctx, user_id: str):
    ctx.reply(f"banned {user_id}")

@admin.command("announce")
def announce(ctx, *parts: str):
    ctx.reply(" ".join(parts))
```

Responds to `!admin ban <id>` and `!mod announce <text>`.

### Cooldowns and checks

```python
@bot.cooldown(rate=1, per=30, bucket="user")
@bot.command("quote")
def quote(ctx):
    ctx.reply("one quote per 30 seconds per user")

@bot.check(lambda ctx: ctx.author_name != "blocked-user")
@bot.command("hello")
def hello(ctx):
    ctx.reply("hi")
```

### Background loops

```python
@bot.loop(seconds=60, wait_until_ready=True)
def heartbeat(ctx):
    print("alive on", ctx.bot.options.instance_url)
```

### Waiting for events

```python
msg_ctx = await bot.wait_for(
    "message",
    check=lambda ctx: ctx.content == "!ready",
    timeout=30,
)
await msg_ctx.reply_async("acknowledged")

await bot.wait_until_ready()
```

### Built-in help command

```python
bot.install_help_command()
print(bot.format_help())
print(bot.format_help("ping"))
```

### Verbose logging

```python
bot = Bot(BotOptions(
    instance="https://chat.example.org",
    username="my_bot",
    password="secret",
    verbose=True,
))
```

Outputs human-readable logs:

```
14:02:11 | INFO  | bot | Starting bot user=my_bot instance=https://chat.example.org
14:02:11 | INFO  | bot | Websocket connected; bot is ready
14:02:15 | DEBUG | bot | Matched command name=ping author=alice args=[]
```

---

## Bot Context Reference

Every handler receives a `BotContext` object:

| Property / Method | Description |
|---|---|
| `ctx.content` | Full message text |
| `ctx.command_text` | Text after the command name |
| `ctx.author_id` | Sender's user ID |
| `ctx.author_name` | Sender's username |
| `ctx.channel_id` | Channel the message arrived in |
| `ctx.reply("text")` | Send a reply to the same channel |
| `await ctx.reply_async("text")` | Async reply |
| `ctx.send(channel_id, "text")` | Send to a specific channel |
| `ctx.mark_as_read()` | Mark the message as read |

---

## Connecting to a Local Instance

```python
ClientOptions(
    host="localhost",
    port=7575,
    username="admin",
    password="secret",
)
```

`host` + `port` and `instance` (URL) are both accepted.

---

## License

Released under the [GNU General Public License v3.0](LICENSE).
