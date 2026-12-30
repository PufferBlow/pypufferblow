"""Client wiring: each facade needs a sign-in, builds itself once, and every route it holds is absolute."""

from __future__ import annotations

import pytest

from pypufferblow.client import Client, ClientOptions
from pypufferblow.exceptions import FaildToInitChannels
from pypufferblow.models.route_model import Route
from pypufferblow.models.user_model import UserModel
from pypufferblow.realtime import ProtocolClient
from pypufferblow.websocket import GlobalWebSocket

BASE = "https://chat.example.org"


def fresh() -> Client:
    return Client(ClientOptions(instance=BASE, username="user1", password="12345678"))


def signed_in() -> Client:
    client = fresh()
    client.users.is_signed_in = True
    client.users.user = UserModel()
    client.users.user.auth_token = "tok"
    client.users.user.is_admin = True
    client.users.user.is_server_owner = True
    return client


NEEDS_SIGN_IN = ["storage", "admin", "websocket", "realtime", "decentralized_auth", "calls", "access", "federation"]


@pytest.mark.parametrize("facade", NEEDS_SIGN_IN)
def test_a_facade_refuses_to_build_before_sign_in(facade):
    client = fresh()
    with pytest.raises(Exception, match="(?i)authentication|sign_in"):
        getattr(client, facade)()


def test_channels_need_a_signed_in_user_first():
    with pytest.raises(FaildToInitChannels):
        fresh().channels()


def test_system_works_without_a_sign_in_and_carries_the_token_once_signed_in():
    client = fresh()
    assert client.system().auth_token is None
    assert signed_in().system().auth_token == "tok"


def test_a_facade_replaces_itself_with_the_built_object():
    client = signed_in()
    built = client.admin()
    assert client.admin is built and built.auth_token == "tok"


def test_websocket_and_realtime_use_the_token_and_instance():
    client = signed_in()
    ws = client.websocket(protocol=False)
    assert isinstance(ws, GlobalWebSocket) and ws.protocol is False and ws.auth_token == "tok"
    assert ws.ws_base_url == "wss://chat.example.org"

    live = signed_in().realtime()
    assert isinstance(live, ProtocolClient)


# Every route a facade holds must be absolute. A route left at its class-level (relative) default
# would be sent as a bare "/api/v1/..." path, which requests rejects.
FACADES = ["users", "channels", "storage", "system", "admin", "decentralized_auth", "calls", "access", "federation"]


@pytest.mark.parametrize("facade", FACADES)
def test_every_route_on_a_built_facade_points_at_the_instance(facade):
    client = signed_in()
    obj = client.users if facade == "users" else getattr(client, facade)()

    routes = {name: getattr(obj, name) for name in dir(obj) if name.endswith("_API_ROUTE") and isinstance(getattr(obj, name), Route)}

    assert routes, f"{facade} exposes no routes"
    relative = {name: route.api_route for name, route in routes.items() if not route.api_route.startswith(BASE)}
    assert relative == {}


def test_the_organising_routes_are_wired_through_the_client():
    client = signed_in()
    channels = client.channels()
    assert channels.UPDATE_CHANNEL_API_ROUTE.api_route == f"{BASE}/api/v1/channels/{{channel_id}}/update"
    assert channels.PIN_API_ROUTE.api_route.endswith("/messages/{message_id}/pin")
    assert client.system().HEALTH_API_ROUTE.api_route == f"{BASE}/api/v1/system/health"
    assert client.users.UPDATE_APPEARANCE_API_ROUTE.api_route == f"{BASE}/api/v1/users/profile/appearance"


# ── options ───────────────────────────────────────────────────────


def test_options_convert_for_each_facade_with_the_same_instance():
    options = ClientOptions(instance=BASE, username="u", password="p")
    user = UserModel()
    options.user = user

    users = options.to_users_options()
    channels = options.to_channels_options()

    assert users.instance_url == channels.instance_url == BASE
    assert (users.username, users.password) == ("u", "p")
    assert channels.user is user
