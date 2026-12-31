"""
The connection a bot with a token works over.

A bot token is only accepted on the live connection, so such a bot both receives and sends through one
:class:`~pypufferblow.realtime.ProtocolClient`. This runs it for the synchronous bot framework on two
threads: one owns the connection, the other runs the bot's handlers. A handler can therefore wait for
a reply from the server (``ctx.reply(...)``) without blocking the connection that brings it.

It has the same ``on_*`` callbacks and ``connect``/``disconnect`` as :class:`~pypufferblow.websocket.GlobalWebSocket`.
"""

from __future__ import annotations

__all__ = ["BotSession"]

import asyncio
import threading
from collections.abc import Callable, Coroutine
from typing import Any

from pypufferblow.models.message_model import WebSocketMessage
from pypufferblow.protocol import EventFrame, ProtocolError, ProtocolMessage, event_to_legacy
from pypufferblow.realtime import ProtocolClient


class BotSession:
    def __init__(self, token: str, instance_url: str) -> None:
        #: The bot's author id (``bot:<id>``), known once it has sent a message.
        self.author_id: str | None = None
        self.on_message: Callable[[WebSocketMessage], None] | None = None
        #: Called with the data of each slash command someone uses.
        self.on_interaction: Callable[[dict], None] | None = None
        self.on_connected: Callable[[], None] | None = None
        self.on_disconnected: Callable[[str], None] | None = None
        self.on_error: Callable[[Exception], None] | None = None

        self._token = token
        self._instance_url = instance_url
        self._client: ProtocolClient | None = None
        self._connection: asyncio.AbstractEventLoop | None = None
        self._handlers: asyncio.AbstractEventLoop | None = None
        self._threads: list[threading.Thread] = []

    def connect(self) -> None:
        """Connect and wait for the server to accept the token.

        Raises:
            ProtocolError: The server could not be reached or refused the token.
        """
        self._connection = self._start_loop("pypufferblow-bot-connection")
        self._handlers = self._start_loop("pypufferblow-bot-handlers")
        try:
            self._run(self._open())
        except ProtocolError:
            self.disconnect()
            raise ProtocolError(
                "NOT_CONNECTED", "Could not connect: check the instance address and the bot token."
            ) from None

    def disconnect(self) -> None:
        if self._connection is None:
            return
        if self._client is not None:
            self._run(self._client.close())
        for loop in (self._connection, self._handlers):
            loop.call_soon_threadsafe(loop.stop)
        for thread in self._threads:
            if thread is not threading.current_thread():  # a handler may be the one stopping the bot
                thread.join(timeout=5)
        self._client = self._connection = self._handlers = None
        self._threads = []

    # ── sending ────────────────────────────────────────────────

    def require_channels(self, channel_ids: frozenset[str]) -> None:
        """Make sure the bot can hear each of these channels.

        Raises:
            ValueError: One does not exist, or the bot may not see it.
        """
        for channel_id in sorted(channel_ids):
            try:
                self._run(self._live().subscribe(channel_id))
            except ProtocolError as error:
                raise ValueError(f"The bot cannot listen to channel {channel_id}: {error.message}") from None

    def create_message(
        self,
        channel_id: str,
        content: str,
        attachments: list[str] | None = None,
        reply_to_message_id: str | None = None,
    ) -> ProtocolMessage:
        message = self._run(
            self._live().create_message(
                channel_id, content, attachments=attachments or (), reply_to_message_id=reply_to_message_id
            )
        )
        self.author_id = message.author_id
        return message

    def edit_message(self, channel_id: str, message_id: str, content: str) -> None:
        self._run(self._live().edit_message(channel_id, message_id, content))

    def delete_message(self, channel_id: str, message_id: str) -> None:
        self._run(self._live().delete_message(channel_id, message_id))

    def register_commands(self, commands: list[dict], channels: frozenset[str] | None) -> None:
        """Tell the server the bot's slash commands, replacing what it had.

        Raises:
            ProtocolError: The server refused them.
        """
        data = {"commands": commands, "channels": sorted(channels) if channels else None}
        try:
            self._run(self._live().send("commands.register", data))
        except ProtocolError as error:
            # A server from before slash commands: nothing to clear there.
            if commands or error.code != "UNKNOWN_COMMAND":
                raise

    def reply_privately(self, interaction_id: str, content: str) -> None:
        data = {"interaction_id": interaction_id, "content": content}
        self._run(self._live().send("interaction.reply", data))

    # ── internals ──────────────────────────────────────────────

    def _start_loop(self, name: str) -> asyncio.AbstractEventLoop:
        loop = asyncio.new_event_loop()

        def run() -> None:
            asyncio.set_event_loop(loop)
            try:
                loop.run_forever()
            finally:
                loop.close()

        thread = threading.Thread(target=run, name=name, daemon=True)
        thread.start()
        self._threads.append(thread)
        return loop

    def _run(self, coroutine: Coroutine) -> Any:
        """Run on the connection's thread and wait for the result."""
        return asyncio.run_coroutine_threadsafe(coroutine, self._connection).result()

    def _live(self) -> ProtocolClient:
        if self._client is None:
            raise ProtocolError("NOT_CONNECTED", "The bot is not running.")
        return self._client

    async def _open(self) -> None:
        self._client = ProtocolClient(
            self._token,
            self._instance_url,
            on_event=self._on_event,
            on_connect=lambda: self._to_handlers(self.on_connected),
            on_disconnect=lambda: self._to_handlers(self.on_disconnected, "Connection lost"),
        )
        await self._client.start()

    def _on_event(self, frame: EventFrame) -> None:
        if frame.name == "interaction.created":
            self._to_handlers(self.on_interaction, frame.data)
            return
        legacy = event_to_legacy(frame)
        if legacy is not None:
            self._to_handlers(self.on_message, WebSocketMessage().parse_json(legacy))

    def _to_handlers(self, callback: Callable[..., None] | None, *args: Any) -> None:
        loop = self._handlers
        if callback is not None and loop is not None:
            loop.call_soon_threadsafe(self._call, callback, args)

    def _call(self, callback: Callable[..., None], args: tuple) -> None:
        try:
            callback(*args)
        except Exception as error:  # noqa: BLE001 - one failing handler must not stop the bot
            if self.on_error is None:
                raise
            self.on_error(error)
