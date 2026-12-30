"""Users: requests sent, local state kept in step, and every failure reply turned into an exception."""

from __future__ import annotations

import pytest

import pypufferblow.users as module
from pypufferblow.exceptions import (
    BadAuthToken,
    InvalidPassword,
    InvalidProfileValue,
    InvalidStatusValue,
    ServerError,
    UsernameAlreadyExists,
    UsernameNotFound,
)
from pypufferblow.models.route_model import Route
from pypufferblow.users import Users, UsersOptions

BASE = "https://chat.example.org"
PROFILE = {"user_data": {"user_id": "u1", "username": "ada", "status": "online"}}


class Reply:
    def __init__(self, status: int = 200, body: dict | None = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body if body is not None else {}, text

    def json(self) -> dict:
        return self._body


@pytest.fixture
def sdk(monkeypatch):
    calls: list[dict] = []
    state = {"reply": Reply(), "queue": []}

    def fake(method):
        def call(url, **kwargs):
            calls.append({"method": method, "url": url, **kwargs})
            return state["queue"].pop(0) if state["queue"] else state["reply"]

        return call

    for method in ("get", "post", "put"):
        monkeypatch.setattr(module.requests, method, fake(method.upper()))
    users = Users(UsersOptions(instance=BASE, username="ada", password="pw"))
    for name in dir(Users):
        route = getattr(Users, name)
        if name.endswith("_API_ROUTE") and isinstance(route, Route):
            setattr(users, name, Route(BASE + route.api_route, route.methods))
    users.user.auth_token = None
    return users, calls, state


def signed_in(users):
    users.user.auth_token = "secret-token"
    users.is_signed_in = True
    return users


# ── sign up / in ──────────────────────────────────────────────────


def test_sign_up_keeps_the_token_and_the_profile(sdk):
    users, calls, state = sdk
    state["queue"] = [Reply(201, {"auth_token": "tok"}), Reply(200, PROFILE)]

    users.sign_up()

    assert calls[0]["json"] == {"username": "ada", "password": "pw"}
    assert users.is_signed_in and users.user.auth_token == "tok" and users.user.username == "ada"


def test_sign_up_errors(sdk):
    users, _, state = sdk
    state["reply"] = Reply(409)
    with pytest.raises(UsernameAlreadyExists):
        users.sign_up()
    state["reply"] = Reply(429)
    with pytest.raises(ServerError, match="429"):
        users.sign_up()
    assert users.is_signed_in is False


def test_sign_in_returns_the_token_and_reuses_it_afterwards(sdk):
    users, calls, state = sdk
    state["queue"] = [Reply(200, {"auth_token": "tok"}), Reply(200, PROFILE)]

    assert users.sign_in() == "tok"
    assert calls[0]["method"] == "GET" and calls[0]["params"] == {"username": "ada", "password": "pw"}
    assert users.sign_in() == "tok" and len(calls) == 2  # no second request


@pytest.mark.parametrize("status,error", [(404, UsernameNotFound), (401, InvalidPassword), (500, ServerError)])
def test_sign_in_errors(sdk, status, error):
    users, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(error):
        users.sign_in()
    assert users.is_signed_in is False


# ── profile ───────────────────────────────────────────────────────


def test_profile_of_someone_else_and_its_errors(sdk):
    users, calls, state = sdk
    signed_in(users)
    state["reply"] = Reply(200, PROFILE)

    profile = users.get_user_profile("u9")

    assert calls[0]["json"] == {"auth_token": "secret-token", "user_id": "u9"}
    assert profile.username == "ada" and profile.auth_token == "secret-token"
    for status, error in ((400, BadAuthToken), (404, BadAuthToken), (500, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            users.get_user_profile()


def test_update_username(sdk):
    users, calls, state = sdk
    signed_in(users)
    users.update_username("grace")
    assert calls[0]["method"] == "PUT" and calls[0]["json"]["new_username"] == "grace" and users.user.username == "grace"

    state["reply"] = Reply(409)
    with pytest.raises(UsernameAlreadyExists):
        users.update_username("taken")
    state["reply"] = Reply(500)
    with pytest.raises(ServerError):
        users.update_username("other")
    assert users.user.username == "grace"  # a failed rename changes nothing locally


def test_update_status(sdk):
    users, calls, state = sdk
    signed_in(users)
    users.update_user_status("online")
    assert users.user.status == "online" and calls[0]["json"]["status"] == "online"

    state["reply"] = Reply(400)
    with pytest.raises(InvalidStatusValue):
        users.update_user_status("nonsense")
    state["reply"] = Reply(500)
    with pytest.raises(ServerError):
        users.update_user_status("idle")
    assert users.user.status == "online"


def test_update_password(sdk):
    users, calls, state = sdk
    signed_in(users)
    users.update_user_password("old", "new")
    assert calls[0]["json"] == {"old_password": "old", "new_password": "new", "auth_token": "secret-token"}

    state["reply"] = Reply(401)
    with pytest.raises(InvalidPassword):
        users.update_user_password("bad", "new")
    state["reply"] = Reply(400)  # used to look like a success
    with pytest.raises(ServerError):
        users.update_user_password("old", "short")


def test_update_about(sdk):
    users, _, state = sdk
    signed_in(users)
    users.update_user_about("hello")
    assert users.user.about == "hello"
    state["reply"] = Reply(404)
    with pytest.raises(BadAuthToken):
        users.update_user_about("x")
    state["reply"] = Reply(500)
    with pytest.raises(ServerError):
        users.update_user_about("x")
    assert users.user.about == "hello"


def test_profile_text_sends_only_what_is_given(sdk):
    users, calls, state = sdk
    signed_in(users)

    users.update_user_profile_text()
    assert calls == []
    users.update_user_profile_text(pronouns="  they/them ", custom_status="")

    assert calls[0]["json"] == {"auth_token": "secret-token", "pronouns": "  they/them ", "custom_status": ""}
    assert users.user.pronouns == "they/them" and users.user.custom_status is None


def test_profile_text_and_appearance_errors(sdk):
    users, _, state = sdk
    signed_in(users)
    state["reply"] = Reply(422, {"error_code": "validation.too_long", "message": "Too long", "details": {"field": "pronouns"}})
    with pytest.raises(InvalidProfileValue, match="Too long"):
        users.update_user_profile_text(pronouns="x" * 99)
    with pytest.raises(InvalidProfileValue):
        users.update_user_appearance(accent_color="nope")
    for status, error in ((401, BadAuthToken), (500, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            users.update_user_profile_text(pronouns="x")


def test_appearance_sends_the_given_fields_and_keeps_the_answer(sdk):
    users, calls, state = sdk
    signed_in(users)
    state["reply"] = Reply(200, {"avatar_url": "/a.png", "banner_url": None, "profile_settings": {"tone": "sky"}})

    result = users.update_user_appearance(avatar_kind="fish", banner_kind="pattern", accent_color="#fff", shuffle_avatar_seed=True, profile_settings={"tone": "sky"})

    assert calls[0]["json"] == {
        "auth_token": "secret-token",
        "avatar_kind": "fish",
        "banner_kind": "pattern",
        "accent_color": "#fff",
        "shuffle_avatar_seed": True,
        "profile_settings": {"tone": "sky"},
    }
    assert result["avatar_url"] == "/a.png"
    assert users.user.avatar_url == "/a.png" and users.user.accent_color == "#fff" and users.user.profile_settings == {"tone": "sky"}


# ── account ───────────────────────────────────────────────────────


def test_delete_account(sdk):
    users, calls, state = sdk
    signed_in(users)

    users.delete_account()

    assert calls[0]["url"] == BASE + "/api/v1/users/delete"
    assert calls[0]["json"] == {"auth_token": "secret-token", "password": "pw"}
    assert users.is_signed_in is False


def test_delete_account_errors(sdk):
    users, _, state = sdk
    signed_in(users)
    cases = [
        (Reply(401, {"error_code": "auth.invalid_credentials"}), InvalidPassword),
        (Reply(401, {"error_code": "auth.token_expired"}), BadAuthToken),
        (Reply(409), ServerError),
        (Reply(500), ServerError),
    ]
    for reply, error in cases:
        state["reply"] = reply
        with pytest.raises(error):
            users.delete_account()
    assert users.is_signed_in is True


def test_reset_auth_token(sdk):
    users, _, state = sdk
    signed_in(users)
    state["reply"] = Reply(200, {"auth_token": "fresh", "auth_token_expire_time": "soon"})
    users.reset_user_auth_token()
    assert users.user.auth_token == "fresh" and users.user.auth_token_expire_time == "soon"

    for status, error in ((404, InvalidPassword), (400, BadAuthToken), (500, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            users.reset_user_auth_token()
    assert users.user.auth_token == "fresh"


# ── pictures and listing ──────────────────────────────────────────


@pytest.mark.parametrize("method,key,attribute", [("upload_user_avatar", "avatar_url", "avatar_url"), ("upload_user_banner", "banner_url", "banner_url")])
def test_picture_uploads(sdk, tmp_path, method, key, attribute):
    users, calls, state = sdk
    signed_in(users)
    picture = tmp_path / "p.png"
    picture.write_bytes(b"png")
    state["reply"] = Reply(201, {key: "/storage/p"})

    assert getattr(users, method)(str(picture)) == "/storage/p"
    assert getattr(users.user, attribute) == "/storage/p" and calls[0]["data"] == {"auth_token": "secret-token"}

    for status, error in ((400, BadAuthToken), (404, BadAuthToken), (500, Exception), (413, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            getattr(users, method)(str(picture))


def test_list_users(sdk):
    users, calls, state = sdk
    signed_in(users)
    state["reply"] = Reply(200, {"users": [{"user_id": "u1", "username": "ada"}, {"user_id": "u2", "username": "bob"}]})

    assert [u.username for u in users.list_users()] == ["ada", "bob"]
    assert calls[0]["params"] == {"auth_token": "secret-token"}
    for status, error in ((400, BadAuthToken), (500, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            users.list_users()


# ── async wrappers ────────────────────────────────────────────────


def test_the_async_wrappers_call_the_same_methods(sdk):
    import asyncio

    users, calls, state = sdk
    signed_in(users)
    state["reply"] = Reply(200, {**PROFILE, "users": [], "auth_token": "fresh"})

    async def run():
        await users.update_username_async("grace")
        await users.update_user_password_async("a", "b")
        await users.update_user_about_async("hi")
        await users.update_user_profile_text_async(pronouns="she/her")
        await users.get_user_profile_async()
        await users.list_users_async()
        await users.reset_user_auth_token_async()

    asyncio.run(run())

    assert len(calls) == 7 and calls[0]["json"]["new_username"] == "grace"
