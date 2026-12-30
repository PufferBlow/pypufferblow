from __future__ import annotations

import pytest

import pypufferblow.decentralized_auth as module
from pypufferblow.decentralized_auth import DecentralizedAuth, DecentralizedAuthOptions
from pypufferblow.exceptions import BadAuthToken, ServerError
from pypufferblow.models.route_model import Route
from pypufferblow.routes import decentralized_auth_routes

BASE = "https://chat.example.org"


class Reply:
    def __init__(self, status: int = 200, body: dict | None = None, text: str = "boom") -> None:
        self.status_code, self._body, self.text = status, body or {}, text

    def json(self) -> dict:
        return self._body


@pytest.fixture
def sdk(monkeypatch):
    calls: list[dict] = []
    state = {"reply": Reply()}

    def post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return state["reply"]

    monkeypatch.setattr(module.requests, "post", post)
    client = DecentralizedAuth(DecentralizedAuthOptions(auth_token="secret-token", instance=BASE))
    for name, index in [
        ("CHALLENGE_API_ROUTE", 0),
        ("VERIFY_API_ROUTE", 1),
        ("INTROSPECT_API_ROUTE", 2),
        ("REVOKE_API_ROUTE", 3),
    ]:
        setattr(client, name, Route(BASE + decentralized_auth_routes[index].api_route, decentralized_auth_routes[index].methods))
    return client, calls, state


def test_issue_challenge_posts_the_node_and_returns_the_body(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"challenge_id": "c1"})
    assert client.issue_challenge("node-1") == {"challenge_id": "c1"}
    assert calls[0]["url"] == BASE + "/api/v1/auth/decentralized/challenge"
    assert calls[0]["json"] == {"auth_token": "secret-token", "node_id": "node-1"}


def test_verify_challenge_sends_the_signature_without_the_user_token(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"session_token": "s"})
    assert client.verify_challenge("c1", "pk", "sig", "secret") == {"session_token": "s"}
    assert calls[0]["json"] == {
        "challenge_id": "c1",
        "node_public_key": "pk",
        "challenge_signature": "sig",
        "shared_secret": "secret",
    }


def test_introspect_sends_only_the_session_token(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"active": True})
    assert client.introspect_session("tok") == {"active": True}
    assert calls[0]["json"] == {"session_token": "tok"}


def test_revoke_sends_the_session_id_with_the_user_token(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"revoked": True})
    assert client.revoke_session("sid") == {"revoked": True}
    assert calls[0]["json"] == {"auth_token": "secret-token", "session_id": "sid"}


@pytest.mark.parametrize("status", [400, 404])
def test_bad_credentials_map_to_bad_auth_token(sdk, status):
    client, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(BadAuthToken):
        client.issue_challenge("n")
    with pytest.raises(BadAuthToken):
        client.revoke_session("sid")


def test_other_failures_become_server_errors_carrying_the_body(sdk):
    client, _, state = sdk
    state["reply"] = Reply(500, text="kaput")
    for call in (
        lambda: client.issue_challenge("n"),
        lambda: client.verify_challenge("c", "k", "s", "x"),
        lambda: client.introspect_session("t"),
        lambda: client.revoke_session("s"),
    ):
        with pytest.raises(ServerError, match="kaput"):
            call()
