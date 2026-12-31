"""Slash commands: a person uses them, a bot with a real token answers, on a real server."""

from __future__ import annotations

import asyncio
import queue

import pytest

from pypufferblow import Bot, BotOptions, UserId
from pypufferblow.protocol import ProtocolError
from pypufferblow.realtime import ProtocolClient


class Person:
    """Someone at the app: the owner, using commands over their own connection."""

    def __init__(self, server) -> None:
        self.server = server

    def run(self, action):
        """``action(client, events)`` on a fresh connection."""

        async def connected():
            events: asyncio.Queue = asyncio.Queue()
            client = ProtocolClient(self.server.owner_token, self.server.url, on_event=events.put_nowait)
            async with client:
                return await action(client, events)

        return asyncio.run(asyncio.wait_for(connected(), 30))

    def commands(self, channel: str) -> list[dict]:
        async def listed(client, events):
            return (await client.send("commands.list", {"channel_id": channel}))["commands"]

        return self.run(listed)

    def use(self, channel: str, name: str, options: dict | None = None) -> str:
        """Use a command and return the text of the private answer."""

        async def use(client, events):
            listed = (await client.send("commands.list", {"channel_id": channel}))["commands"]
            [bot_id] = [c["bot_id"] for c in listed if c["name"] == name and c["online"]]
            invoke = {"channel_id": channel, "bot_id": bot_id, "name": name, "options": options or {}}
            await client.send("command.invoke", invoke)
            while (event := await events.get()).name != "interaction.replied":
                pass
            return event.data["content"]

        return self.run(use)


@pytest.fixture
def channel(server) -> str:
    return server.create_channel()


@pytest.fixture
def bot(server, channel):
    bot = Bot(BotOptions(instance=server.url, token=server.create_bot(), channels=channel))
    yield bot
    bot.stop()


def test_the_commands_of_a_bot_are_listed(server, channel, bot):
    @bot.slash("roll", description="Roll dice")
    def roll(ctx, sides: int = 6, loud: bool = False):
        pass

    @bot.slash()
    def greet(ctx, who: UserId):
        pass

    bot.start()

    listed = {c["name"]: c for c in Person(server).commands(channel)}
    assert listed["roll"]["description"] == "Roll dice"
    assert [(o["name"], o["type"], o["required"]) for o in listed["roll"]["options"]] == [
        ("sides", "integer", False),
        ("loud", "boolean", False),
    ]
    assert listed["greet"]["options"][0]["type"] == "user"
    assert Person(server).commands(server.create_channel()) == []  # not a channel the bot takes commands in


def test_a_private_answer(server, channel, bot):
    @bot.slash()
    def add(ctx, a: int, b: int = 1):
        ctx.reply(f"{ctx.author_name}: {a + b}", private=True)

    bot.start()

    assert Person(server).use(channel, "add", {"a": 2, "b": 3}) == "owner: 5"
    assert Person(server).use(channel, "add", {"a": 2}) == "owner: 3"


def test_a_private_answer_can_be_read_later(server, channel, bot):
    @bot.slash()
    def secret(ctx):
        ctx.reply("17", private=True)

    bot.start()
    person = Person(server)
    person.use(channel, "secret")

    async def saved(client, events):
        return (await client.send("interaction.replies", {"channel_id": channel}))["replies"]

    assert [(r["command"], r["content"]) for r in person.run(saved)] == [("secret", "17")]


def test_an_async_handler_can_answer_for_everyone(server, channel, bot):
    heard: queue.Queue = queue.Queue()

    @bot.slash()
    async def announce(ctx, text: str):
        await ctx.reply_async(text)
        await ctx.reply_async("sent", private=True)

    @bot.on_event("message")
    def on_message(ctx):
        heard.put(ctx.content)

    bot.start()

    assert Person(server).use(channel, "announce", {"text": "tea is ready"}) == "sent"
    assert heard.get(timeout=10) == "tea is ready"


def test_cooldowns_work_on_slash_commands(server, channel, bot):
    refused: queue.Queue = queue.Queue()

    @bot.slash()
    @bot.cooldown(1, 60)
    def once(ctx):
        ctx.reply("done", private=True)

    @bot.on_event("error")
    def on_error(ctx):
        refused.put(type(ctx.error).__name__)

    bot.start()
    person = Person(server)
    assert person.use(channel, "once") == "done"

    async def again(client, events):
        [command] = (await client.send("commands.list", {"channel_id": channel}))["commands"]
        await client.send(
            "command.invoke", {"channel_id": channel, "bot_id": command["bot_id"], "name": "once", "options": {}}
        )

    person.run(again)
    assert refused.get(timeout=10) == "CommandOnCooldown"


def test_commands_go_when_the_bot_no_longer_has_them(server, channel):
    token = server.create_bot()
    first = Bot(BotOptions(instance=server.url, token=token, channels=channel))
    first.slash("old")(lambda ctx: None)
    first.start()
    first.stop()

    assert [c["online"] for c in Person(server).commands(channel)] == [False]

    Bot(BotOptions(instance=server.url, token=token, channels=channel)).start().stop()
    assert Person(server).commands(channel) == []


def test_an_offline_bot_cannot_be_used(server, channel):
    bot = Bot(BotOptions(instance=server.url, token=server.create_bot(), channels=channel))
    bot.slash("gone")(lambda ctx: None)
    bot.start()
    [command] = Person(server).commands(channel)
    bot.stop()

    async def use(client, events):
        await client.send(
            "command.invoke", {"channel_id": channel, "bot_id": command["bot_id"], "name": "gone", "options": {}}
        )

    with pytest.raises(ProtocolError, match="offline"):
        Person(server).run(use)


def test_a_parameter_that_cannot_be_an_option_is_refused(server):
    bot = Bot(BotOptions(instance=server.url, token="pbb_unused.unused"))

    with pytest.raises(TypeError, match="cannot be a slash command option"):

        @bot.slash()
        def bad(ctx, things: list):
            pass
