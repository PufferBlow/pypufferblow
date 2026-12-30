"""GlobalWebSocket (the callback-style connection) against a real local websocket server."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest
import websockets

from pypufferblow.websocket import GlobalWebSocket, WebSocketBase, create_global_websocket


def event(seq: int, event_id: str, text: str = "hi") -> str:
    return json.dumps(
        {
            "type": "event",
            "version": 1,
            "id": event_id,
            "name": "message.created",
            "channel_id": "c1",
            "seq": seq,
            "epoch": "ep_1",
            "data": {
                "id": f"m{seq}",
                "channel_id": "c1",
                "author_id": "u1",
                "author_name": "ada",
                "author_avatar_url": None,
                "content": text,
                "attachments": [],
                "reactions": [],
                "created_at": "2030-01-01T10:00:00+00:00",
                "edit_count": 0,
                "last_edited_at": None,
            },
        }
    )


HELLO = json.dumps({"type": "hello", "version": 1, "supported": [1], "session_id": "s", "epoch": "ep_1"})


class LiveServer:
    """Runs a websocket server on its own thread; `frames` are sent after hello, `received` collects what clients send."""

    def __init__(self, frames=(), close_after=None):
        self.frames, self.close_after = list(frames), close_after
        self.received: list[str] = []
        self.offered: list[list[str]] = []
        self.paths: list[str] = []
        self.connections = 0
        self.port = 0
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None

    async def _handler(self, ws):
        self.connections += 1
        self.paths.append(ws.request.path)
        self.offered.append(list(ws.request.headers.get_all("Sec-WebSocket-Protocol")))
        await ws.send(HELLO)
        for frame in self.frames:
            await ws.send(frame)
        if self.close_after:
            await ws.close(code=1011)
            return
        try:
            async for raw in ws:
                self.received.append(raw)
        except websockets.ConnectionClosed:
            pass

    async def _main(self):
        self._stop = asyncio.Event()
        async with websockets.serve(self._handler, "127.0.0.1", 0, subprotocols=None) as server:
            self.port = server.sockets[0].getsockname()[1]
            self._loop = asyncio.get_running_loop()
            self._ready.set()
            await self._stop.wait()

    def __enter__(self):
        self.thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)
        self.thread.start()
        assert self._ready.wait(5)
        return self

    def __exit__(self, *exc):
        self._loop.call_soon_threadsafe(self._stop.set)
        self.thread.join(5)


def wait_for(condition, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


# ── construction ──────────────────────────────────────────────────


def test_urls_carry_the_protocol_flag_and_the_right_scheme():
    assert GlobalWebSocket("tok", "https://chat.example.org")._get_ws_url() == "wss://chat.example.org/ws?auth_token=tok&protocol=1"
    assert GlobalWebSocket("tok", "http://localhost:7575", protocol=False)._get_ws_url() == "ws://localhost:7575/ws?auth_token=tok"


def test_the_base_class_has_no_url_of_its_own():
    with pytest.raises(NotImplementedError):
        WebSocketBase("tok", "http://localhost:7575")._get_ws_url()


def test_create_global_websocket_wires_the_callbacks():
    callbacks = {name: (lambda *a: None) for name in ("on_message", "on_connected", "on_disconnected", "on_error")}

    ws = create_global_websocket("tok", instance="https://chat.example.org", **callbacks)
    legacy = create_global_websocket("tok", host_port="localhost:7575", protocol=False)

    assert (ws.on_message, ws.on_connected, ws.on_disconnected, ws.on_error) == tuple(callbacks.values())
    assert ws.protocol is True and ws.ws_base_url == "wss://chat.example.org"
    assert legacy.protocol is False and legacy.ws_base_url.startswith("ws://")


def test_reconnect_policy():
    ws = GlobalWebSocket("tok", "http://localhost:7575")
    assert ws._should_reconnect() is False  # not running yet
    ws.running = True
    assert ws._should_reconnect() is True
    ws.reconnect_attempts = ws.max_reconnect_attempts
    assert ws._should_reconnect() is False


def test_connect_needs_the_websockets_package(monkeypatch):
    import pypufferblow.websocket as module

    monkeypatch.setattr(module, "websockets", None)
    with pytest.raises(ImportError):
        GlobalWebSocket("tok", "http://localhost:7575").connect()


def test_nothing_can_be_confirmed_before_connecting():
    assert GlobalWebSocket("tok", "http://localhost:7575").send_read_confirmation("m1") is False


# ── frames ────────────────────────────────────────────────────────


def test_events_reach_on_message_in_the_legacy_shape_without_duplicates():
    ws = GlobalWebSocket("tok", "http://localhost:7575")
    seen = []
    ws.on_message = seen.append

    ws._handle_protocol_frame(HELLO)
    ws._handle_protocol_frame(event(1, "evt_1", "first"))
    ws._handle_protocol_frame(event(1, "evt_1", "first"))  # replayed: ignored
    ws._handle_protocol_frame(event(2, "evt_2", "second"))
    ws._handle_protocol_frame(json.dumps({"type": "ack", "version": 1, "id": "x", "data": {}}))  # not an event

    assert [m.message for m in seen] == ["first", "second"]


def test_events_are_ignored_without_a_callback():
    ws = GlobalWebSocket("tok", "http://localhost:7575")
    ws._handle_protocol_frame(event(1, "evt_1"))  # must not raise


def test_legacy_frames_that_are_not_json_are_skipped():
    ws = GlobalWebSocket("tok", "http://localhost:7575", protocol=False)
    seen = []
    ws.on_message = seen.append
    ws.running = True
    frames = iter(['{"message": "hello", "message_id": "m1"}', "not json"])

    class FakeSocket:
        async def recv(self):
            try:
                return next(frames)
            except StopIteration:
                ws.running = False
                return "{}"

    ws.websocket = FakeSocket()
    asyncio.run(ws._handle_messages())

    assert [m.message for m in seen if getattr(m, "message", None)] == ["hello"]


# ── a real connection ─────────────────────────────────────────────


def test_connect_delivers_events_and_keeps_the_token_out_of_the_url():
    with LiveServer(frames=[event(1, "evt_1", "over the wire")]) as server:
        ws = GlobalWebSocket("secret-token", f"http://127.0.0.1:{server.port}")
        seen, connected = [], threading.Event()
        ws.on_message = seen.append
        ws.on_connected = connected.set

        ws.connect()
        ws.connect()  # a second call while running does not start another connection
        try:
            assert connected.wait(5)
            assert wait_for(lambda: len(seen) == 1)
        finally:
            ws.disconnect()

    assert seen[0].message == "over the wire"
    assert server.connections == 1
    assert "secret-token" not in server.paths[0] and "protocol=1" in server.paths[0]
    assert any("bearer.secret-token" in header for header in server.offered[0])
    assert ws.running is False


def test_read_confirmations_are_sent_from_any_thread():
    with LiveServer() as server:
        ws = GlobalWebSocket("tok", f"http://127.0.0.1:{server.port}")
        connected = threading.Event()
        ws.on_connected = connected.set
        ws.connect()
        try:
            assert connected.wait(5)
            assert ws.send_read_confirmation("m1", channel_id="c1") is True
            assert ws.send_read_confirmation("m2") is True
            assert wait_for(lambda: len(server.received) == 2)
        finally:
            ws.disconnect()

    assert json.loads(server.received[0]) == {"type": "read_confirmation", "message_id": "m1", "channel_id": "c1"}
    assert json.loads(server.received[1]) == {"type": "read_confirmation", "message_id": "m2"}


def test_disconnect_closes_the_connection_and_stops_the_thread():
    with LiveServer() as server:
        ws = GlobalWebSocket("tok", f"http://127.0.0.1:{server.port}")
        connected, closed = threading.Event(), threading.Event()
        ws.on_connected = connected.set
        ws.on_disconnected = lambda reason: closed.set()
        ws.connect()
        assert connected.wait(5)

        ws.disconnect()

        assert closed.is_set() and ws.is_connected is False and not ws.thread.is_alive()
        assert ws.send_read_confirmation("m1") is False


def test_a_server_that_hangs_up_is_reconnected_to_after_a_pause():
    with LiveServer(close_after=True) as server:
        ws = GlobalWebSocket("tok", f"http://127.0.0.1:{server.port}")
        ws.reconnect_delay = 0.05
        ws.connect()
        try:
            assert wait_for(lambda: server.connections >= 2)
        finally:
            ws.disconnect()


def test_an_unreachable_server_reports_errors_and_gives_up():
    ws = GlobalWebSocket("tok", "http://127.0.0.1:9")  # nothing listens on the discard port
    ws.reconnect_delay = 0.01
    ws.max_reconnect_attempts = 2
    errors, disconnected = [], []
    ws.on_error = errors.append
    ws.on_disconnected = disconnected.append

    ws.connect()
    ws.thread.join(10)

    assert not ws.thread.is_alive()
    assert len(errors) >= 2 and disconnected
    assert ws.reconnect_attempts == 2 and ws.is_connected is False
