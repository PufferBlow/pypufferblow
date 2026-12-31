"""A bot with a real token against a real server."""

from __future__ import annotations

import base64
import queue

import pytest
import requests

from pypufferblow import Bot, BotOptions
from pypufferblow.protocol import ProtocolError

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWMTcQAAAABJRU5ErkJggg=="
)


def _bot(server, token: str | None = None) -> Bot:
    return Bot(BotOptions(instance=server.url, token=token or server.create_bot()))


@pytest.fixture
def channel(server) -> str:
    return server.create_channel()


@pytest.fixture
def listener(server, channel):
    """A second bot that collects what arrives, so tests see what others see."""
    bot = _bot(server)
    received: queue.Queue = queue.Queue()

    @bot.on_event("message")
    def on_message(ctx):
        if ctx.channel_id == channel:
            received.put(ctx)

    bot.start()
    yield received
    bot.stop()


@pytest.fixture
def bot(server, channel):
    """Started after the channel exists, so it is subscribed to it."""
    bot = _bot(server)
    yield bot
    bot.stop()


def test_a_bot_answers_a_command(server, channel, bot, listener):
    @bot.command("ping")
    def ping(ctx):
        ctx.reply("pong")

    bot.start()
    other = _bot(server).start()
    try:
        other.send_message(channel, "!ping")
        assert [listener.get(timeout=10).content for _ in range(2)] == ["!ping", "pong"]
    finally:
        other.stop()


def test_an_async_handler_can_wait_for_the_next_message(server, channel, bot, listener):
    @bot.command("ask")
    async def ask(ctx):
        await ctx.reply_async("name?")
        answer = await bot.wait_for("message", check=lambda c: c.content.startswith("I am"), timeout=10)
        await ctx.reply_async(f"hello {answer.content.removeprefix('I am ')}")

    bot.start()
    other = _bot(server).start()
    try:
        other.send_message(channel, "!ask")
        assert listener.get(timeout=10).content == "!ask"
        assert listener.get(timeout=10).content == "name?"
        other.send_message(channel, "I am Ada")
        assert listener.get(timeout=10).content == "I am Ada"
        assert listener.get(timeout=10).content == "hello Ada"
    finally:
        other.stop()


def test_a_bot_does_not_answer_itself(channel, bot, listener):
    @bot.message()
    def echo(ctx):
        ctx.reply(ctx.content)

    bot.start()
    bot.send_message(channel, "anyone?")

    assert listener.get(timeout=10).content == "anyone?"
    with pytest.raises(queue.Empty):
        listener.get(timeout=1.5)


def test_a_bot_edits_and_deletes_its_message(channel, bot):
    bot.start()
    message = bot.send_message(channel, "frist")

    bot.edit_message(channel, message.id, "first")
    bot.delete_message(channel, message.id)

    assert message.author_id.startswith("bot:")
    with pytest.raises(ProtocolError):
        bot.edit_message(channel, message.id, "gone")


def test_a_bot_sends_files(server, channel, bot, listener, tmp_path):
    # Larger than one piece, so that it takes several.
    notes = b"a line of notes\n" * 10_000
    (tmp_path / "notes.txt").write_bytes(notes)
    (tmp_path / "dot.png").write_bytes(PNG)
    bot.start()

    sent = bot.send_message(channel, "", attachments=[str(tmp_path / "notes.txt"), str(tmp_path / "dot.png")])

    arrived = listener.get(timeout=10).message.attachments
    assert len(sent.attachments) == len(arrived) == 2
    address = next(a["url"] for a in arrived if a["url"] and a["type"].startswith("text/"))
    assert requests.get(f"{server.url}{address}" if address.startswith("/") else address, timeout=30).content == notes


def test_a_wrong_token_fails_at_start(server):
    bot = _bot(server, token="pbb_0000000000.not-a-real-secret")

    with pytest.raises(ProtocolError, match="bot token"):
        bot.start()


def test_what_needs_an_account_says_so(bot):
    bot.start()

    with pytest.raises(RuntimeError, match="username and password"):
        bot.get_channels_api()
