from __future__ import annotations

from types import SimpleNamespace

import pytest

import pypufferblow.channels as module
from pypufferblow.channels import Channels, ChannelsOptions
from pypufferblow.exceptions import (
    BadAuthToken,
    CategoryNameAlreadyExists,
    CategoryNotFound,
    ChannelNameAlreadyExists,
    ChannelNotFound,
    ExceededMaxMessagesPerPage,
    FaildToRemoveUserFromChannelUserIsAdmin,
    MessageIsTooLong,
    MessageNotFound,
    NotAnAdminOrServerOwner,
    PinLimitReached,
    UserNotFound,
)
from pypufferblow.models.route_model import Route

BASE = "https://chat.example.org"


class Reply:
    def __init__(self, status: int = 200, body: dict | None = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body, text

    def json(self) -> dict:
        if self._body is None:
            raise ValueError("no json")
        return self._body


def make(monkeypatch, *, owner: bool = True, admin: bool = False):
    calls: list[dict] = []
    state = {"reply": Reply(200, {})}

    def fake(method):
        def call(url, **kwargs):
            calls.append({"method": method, "url": url, **kwargs})
            return state["reply"]

        return call

    for method in ("get", "post", "put", "delete"):
        monkeypatch.setattr(module.requests, method, fake(method.upper()))
    user = SimpleNamespace(auth_token="secret-token", is_admin=admin, is_server_owner=owner)
    client = Channels(ChannelsOptions(user=user, instance=BASE))
    for name in dir(Channels):
        route = getattr(Channels, name)
        if name.endswith("_API_ROUTE") and isinstance(route, Route):
            setattr(client, name, Route(BASE + route.api_route, route.methods))
    return client, calls, state


@pytest.fixture
def sdk(monkeypatch):
    return make(monkeypatch)


# ── channels ──────────────────────────────────────────────────────


def test_creating_a_channel_posts_name_and_privacy(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"channel_data": {"channel_id": "c1", "channel_name": "general"}})

    channel = client.create_channel("general", is_private=True)

    assert channel.channel_id == "c1"
    assert calls[0]["json"] == {"channel_name": "general", "is_private": True, "auth_token": "secret-token"}


def test_a_plain_member_is_stopped_before_any_request(monkeypatch):
    client, calls, _ = make(monkeypatch, owner=False, admin=False)

    for call in (lambda: client.create_channel("x"), lambda: client.delete_channel("c"), lambda: client.add_user("c", "u"), lambda: client.remove_user("c", "u")):
        with pytest.raises(NotAnAdminOrServerOwner):
            call()
    assert calls == []


@pytest.mark.parametrize("status,error", [(403, NotAnAdminOrServerOwner), (409, ChannelNameAlreadyExists), (400, BadAuthToken)])
def test_create_channel_error_mapping(sdk, status, error):
    client, _, state = sdk
    state["reply"] = Reply(status, {})
    with pytest.raises(error):
        client.create_channel("general")


def test_delete_channel_uses_the_path_and_maps_errors(sdk):
    client, calls, state = sdk
    client.delete_channel("c-9")
    assert calls[0]["method"] == "DELETE" and calls[0]["url"].endswith("/c-9/delete")
    for status, error in ((403, NotAnAdminOrServerOwner), (404, ChannelNotFound), (400, BadAuthToken)):
        state["reply"] = Reply(status, {})
        with pytest.raises(error):
            client.delete_channel("c-9")


def test_add_user_sends_the_target_and_maps_not_found_by_detail(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"detail": "ok"})
    client.add_user("c1", "u1")
    assert calls[0]["json"] == {"to_add_user_id": "u1", "auth_token": "secret-token"}

    state["reply"] = Reply(404, {"detail": "User u1 not found"})
    with pytest.raises(UserNotFound):
        client.add_user("c1", "u1")
    state["reply"] = Reply(404, {"detail": "Channel c1 not found"})
    with pytest.raises(ChannelNotFound):
        client.add_user("c1", "u1")


def test_add_user_survives_an_error_body_without_a_detail(sdk):
    client, _, state = sdk
    state["reply"] = Reply(403, {})
    with pytest.raises(NotAnAdminOrServerOwner):
        client.add_user("c1", "u1")
    state["reply"] = Reply(400, {})
    with pytest.raises(BadAuthToken):
        client.add_user("c1", "u1")


def test_remove_user_only_blames_the_target_when_the_server_says_so(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(403, {"detail": "Cannot remove a server owner"})
    with pytest.raises(FaildToRemoveUserFromChannelUserIsAdmin):
        client.remove_user("c1", "u1")
    assert calls[0]["params"] == {"to_remove_user_id": "u1", "auth_token": "secret-token"}

    # Any other 403 is the caller's own missing privilege (this used to be reported as "the user is an admin").
    state["reply"] = Reply(403, {"detail": "Missing required privilege: manage_channels"})
    with pytest.raises(NotAnAdminOrServerOwner):
        client.remove_user("c1", "u1")


def test_update_channel_validates_fields_and_unwraps(sdk):
    client, calls, state = sdk
    with pytest.raises(TypeError):
        client.update_channel("c1", colour="red")
    state["reply"] = Reply(200, {"channel_data": {"topic": "hi"}})
    assert client.update_channel("c1", topic="hi") == {"topic": "hi"}
    assert calls[0]["method"] == "PUT" and calls[0]["json"] == {"auth_token": "secret-token", "topic": "hi"}


def test_update_channel_names_a_missing_category(sdk):
    client, _, state = sdk
    state["reply"] = Reply(404, {})
    with pytest.raises(CategoryNotFound):
        client.update_channel("c1", category_id="cat-1")
    with pytest.raises(ChannelNotFound):
        client.update_channel("c1", topic="x")


# ── categories and pins ───────────────────────────────────────────


def test_category_calls_hit_the_right_verbs_and_unwrap(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"categories": [{"category_id": "a"}], "category": {"category_id": "a"}})

    assert client.list_categories() == [{"category_id": "a"}]
    assert client.create_category("Fun") == {"category_id": "a"}
    assert client.rename_category("a", "More fun") == {"category_id": "a"}
    client.delete_category("a")
    assert client.reorder_categories(("b", "a")) == [{"category_id": "a"}]

    assert [c["method"] for c in calls] == ["GET", "POST", "PUT", "DELETE", "PUT"]
    assert calls[1]["json"]["name"] == "Fun" and calls[4]["json"]["category_ids"] == ["b", "a"]


def test_category_errors(sdk):
    client, _, state = sdk
    for status, error in ((404, CategoryNotFound), (409, CategoryNameAlreadyExists), (403, NotAnAdminOrServerOwner), (401, BadAuthToken)):
        state["reply"] = Reply(status, {})
        with pytest.raises(error):
            client.create_category("x")
    state["reply"] = Reply(500, {})
    with pytest.raises(ValueError, match="500"):
        client.create_category("x")


def test_pins(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"pins": [{"message_id": "m"}], "already": False, "removed": True})

    assert client.list_pins("c1") == [{"message_id": "m"}]
    assert client.pin_message("c1", "m") is True
    assert client.unpin_message("c1", "m") is True
    state["reply"] = Reply(200, {"already": True, "removed": False})
    assert client.pin_message("c1", "m") is False and client.unpin_message("c1", "m") is False
    assert calls[1]["url"].endswith("/c1/messages/m/pin")


def test_pin_errors(sdk):
    client, _, state = sdk
    state["reply"] = Reply(409, {})
    with pytest.raises(PinLimitReached):
        client.pin_message("c1", "m")
    state["reply"] = Reply(404, {})
    with pytest.raises(MessageNotFound):
        client.pin_message("c1", "m")


# ── messages ──────────────────────────────────────────────────────


def test_load_messages_parses_and_maps_errors(sdk):
    client, _, state = sdk
    state["reply"] = Reply(200, {"messages": [{"message_id": "m1", "message": "hi"}, {"message_id": "m2", "message": "yo"}]})
    assert [m.message_id for m in client.load_messages("c1")] == ["m1", "m2"]

    state["reply"] = Reply(404, {})
    with pytest.raises(ChannelNotFound):
        client.load_messages("c1")
    state["reply"] = Reply(400, {"detail": "messages_per_page too large"})
    with pytest.raises(ExceededMaxMessagesPerPage):
        client.load_messages("c1")
    state["reply"] = Reply(400, {"detail": "bad token"})
    with pytest.raises(BadAuthToken):
        client.load_messages("c1")
    state["reply"] = Reply(400, {})  # no detail at all must still be a clean error
    with pytest.raises(BadAuthToken):
        client.load_messages("c1")


def test_send_message_without_files(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(201, {})

    client.send_message("c1", "hello")

    assert calls[0]["data"] == {"auth_token": "secret-token", "message": "hello"} and calls[0]["files"] == []


def test_every_attachment_is_sent_and_every_file_closed(sdk, tmp_path):
    client, calls, state = sdk
    state["reply"] = Reply(201, {})
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("A")
    b.write_text("B")
    opened: list = []
    real_open = open

    def tracking_open(*args, **kwargs):
        handle = real_open(*args, **kwargs)
        opened.append(handle)
        return handle

    module.open = tracking_open
    try:
        client.send_message("c1", "two files", attachments=[str(a), str(b)])
    finally:
        del module.open

    sent = calls[0]["files"]
    assert [(field, name) for field, (name, _) in sent] == [("attachments", "a.txt"), ("attachments", "b.txt")]
    assert len(opened) == 2 and all(handle.closed for handle in opened)


def test_a_missing_attachment_closes_the_ones_already_opened(sdk, tmp_path):
    client, calls, _ = sdk
    good = tmp_path / "a.txt"
    good.write_text("A")
    opened: list = []
    real_open = open

    def tracking_open(*args, **kwargs):
        handle = real_open(*args, **kwargs)
        opened.append(handle)
        return handle

    module.open = tracking_open
    try:
        with pytest.raises(FileNotFoundError):
            client.send_message("c1", "x", attachments=[str(good), str(tmp_path / "missing.txt")])
    finally:
        del module.open

    assert calls == [] and opened and all(handle.closed for handle in opened)


def test_attachments_must_be_paths(sdk):
    client, calls, _ = sdk
    with pytest.raises(ValueError, match="file paths"):
        client.send_message("c1", "x", attachments=[b"bytes"])
    assert calls == []


def test_send_message_error_mapping(sdk):
    client, _, state = sdk
    state["reply"] = Reply(400, {"detail": "the message is too long"})
    with pytest.raises(MessageIsTooLong):
        client.send_message("c1", "x")
    state["reply"] = Reply(400, {"detail": "nope"})
    with pytest.raises(BadAuthToken):
        client.send_message("c1", "x")
    state["reply"] = Reply(404, {})
    with pytest.raises(ChannelNotFound):
        client.send_message("c1", "x")
    state["reply"] = Reply(500, {"detail": "database down"})
    with pytest.raises(Exception, match="database down"):
        client.send_message("c1", "x")
    state["reply"] = Reply(502, None)
    with pytest.raises(Exception, match="HTTP 502"):
        client.send_message("c1", "x")


def test_mark_as_read(sdk):
    client, calls, state = sdk
    client.mark_message_as_read("c1", "m1")
    assert calls[0]["method"] == "PUT" and calls[0]["json"] == {"message_id": "m1", "auth_token": "secret-token"}

    state["reply"] = Reply(404, {"detail": "message_id not found"})
    with pytest.raises(MessageNotFound):
        client.mark_message_as_read("c1", "m1")
    state["reply"] = Reply(404, {"detail": "channel not found"})
    with pytest.raises(ChannelNotFound):
        client.mark_message_as_read("c1", "m1")
    state["reply"] = Reply(400, {})
    with pytest.raises(BadAuthToken):
        client.mark_message_as_read("c1", "m1")


# ── uploads ───────────────────────────────────────────────────────


def test_upload_argument_checks(sdk):
    client, calls, _ = sdk
    with pytest.raises(ValueError):
        client.upload_file()
    with pytest.raises(ValueError):
        client.upload_file(file_path="a", file_data=b"x")
    with pytest.raises(ValueError, match="filename"):
        client.upload_file(file_data=b"x")
    with pytest.raises(FileNotFoundError):
        client.upload_file(file_path="/nope/missing.png")
    assert calls == []


def test_upload_from_bytes_and_from_a_path(sdk, tmp_path):
    client, calls, state = sdk
    state["reply"] = Reply(201, {"url": "/storage/uploads/a.png"})
    picture = tmp_path / "a.png"
    picture.write_bytes(b"png")

    assert client.upload_file(file_data=b"png", filename="a.png", directory="avatars") == "/storage/uploads/a.png"
    assert client.upload_file(file_path=str(picture)) == "/storage/uploads/a.png"
    assert calls[0]["data"] == {"auth_token": "secret-token", "directory": "avatars"}
    assert calls[1]["files"]["file"] == ("a.png", b"png")


def test_upload_error_mapping(sdk):
    client, _, state = sdk
    for status, error in ((403, NotAnAdminOrServerOwner), (404, BadAuthToken)):
        state["reply"] = Reply(status, {})
        with pytest.raises(error):
            client.upload_file(file_data=b"x", filename="a")
    state["reply"] = Reply(400, {"detail": "file type not allowed"})
    with pytest.raises(ValueError, match="not allowed"):
        client.upload_file(file_data=b"x", filename="a")
    state["reply"] = Reply(500, {}, text="boom")
    with pytest.raises(Exception, match="500"):
        client.upload_file(file_data=b"x", filename="a")
