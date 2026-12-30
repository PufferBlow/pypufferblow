from __future__ import annotations

import pytest

import pypufferblow.system as module
from pypufferblow.exceptions import BadAuthToken, NotAnAdminOrServerOwner, ServerError
from pypufferblow.models.route_model import Route
from pypufferblow.routes import system_routes
from pypufferblow.system import System, SystemOptions

BASE = "https://chat.example.org"

ROUTE_ATTRS = [
    "LATEST_RELEASE_API_ROUTE",
    "SERVER_STATS_API_ROUTE",
    "SERVER_INFO_API_ROUTE",
    "SERVER_USAGE_API_ROUTE",
    "SERVER_OVERVIEW_API_ROUTE",
    "ACTIVITY_METRICS_API_ROUTE",
    "RECENT_ACTIVITY_API_ROUTE",
    "SERVER_LOGS_API_ROUTE",
    "UPLOAD_AVATAR_API_ROUTE",
    "UPLOAD_BANNER_API_ROUTE",
    "USER_REGISTRATIONS_CHART_API_ROUTE",
    "MESSAGE_ACTIVITY_CHART_API_ROUTE",
    "ONLINE_USERS_CHART_API_ROUTE",
    "CHANNEL_CREATION_CHART_API_ROUTE",
    "USER_STATUS_CHART_API_ROUTE",
    "HEALTH_API_ROUTE",
    "UPDATE_SERVER_APPEARANCE_API_ROUTE",
]


class Reply:
    def __init__(self, status: int = 200, body: dict | None = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body or {}, text

    def json(self) -> dict:
        return self._body


@pytest.fixture
def sdk(monkeypatch):
    calls: list[dict] = []
    state = {"reply": Reply()}

    def fake(method):
        def call(url, **kwargs):
            calls.append({"method": method, "url": url, **kwargs})
            return state["reply"]

        return call

    for method in ("get", "post", "put", "delete"):
        monkeypatch.setattr(module.requests, method, fake(method.upper()))
    client = System(SystemOptions(auth_token="secret-token", instance=BASE))
    for name in ROUTE_ATTRS:
        route = getattr(System, name)
        setattr(client, name, Route(BASE + route.api_route, route.methods))
    client.UPDATE_SERVER_INFO_API_ROUTE = client.SERVER_INFO_API_ROUTE
    return client, calls, state


# ── reads ─────────────────────────────────────────────────────────


def test_server_info_is_read_with_the_token_and_unwrapped(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"server_info": {"server_name": "Home"}})

    assert client.get_server_info() == {"server_name": "Home"}
    assert client.get_instance_info() == {"server_name": "Home"}
    assert calls[0]["method"] == "GET" and calls[0]["url"] == BASE + "/api/v1/system/server-info"
    assert calls[0]["params"] == {"auth_token": "secret-token"}


def test_server_info_errors(sdk):
    client, _, state = sdk
    state["reply"] = Reply(400)
    with pytest.raises(BadAuthToken):
        client.get_server_info()
    state["reply"] = Reply(500)
    with pytest.raises(ServerError):
        client.get_server_info()


def test_usage_and_its_alias(sdk):
    client, _, state = sdk
    state["reply"] = Reply(200, {"server_usage": {"cpu": 3}})
    assert client.get_server_usage() == client.get_instance_usage() == {"cpu": 3}
    state["reply"] = Reply(500)
    with pytest.raises(ServerError):
        client.get_server_usage()


def test_health_returns_the_health_block_and_refuses_non_admins(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"health": {"latency": {"p95": 12}}})
    assert client.get_health()["latency"]["p95"] == 12
    assert calls[0]["params"] == {"auth_token": "secret-token"}
    state["reply"] = Reply(403)
    with pytest.raises(ServerError, match="403"):
        client.get_health()


def test_stats_and_overview_and_activity_metrics_unwrap_their_key(sdk):
    client, _, state = sdk
    state["reply"] = Reply(200, {"statistics": {"users": 4}, "server_overview": {"a": 1}, "activity_metrics": {"b": 2}})
    assert client.get_server_stats() == client.get_instance_stats() == {"users": 4}
    assert client.get_server_overview() == client.get_instance_overview() == {"a": 1}
    assert client.get_activity_metrics() == {"b": 2}


def test_admin_only_reads_map_403_and_400(sdk):
    client, _, state = sdk
    for call in (client.get_server_overview, client.get_activity_metrics):
        state["reply"] = Reply(403)
        with pytest.raises(NotAnAdminOrServerOwner):
            call()
        state["reply"] = Reply(400)
        with pytest.raises(BadAuthToken):
            call()
    state["reply"] = Reply(400)
    with pytest.raises(BadAuthToken):
        client.get_server_stats()


def test_recent_activity_sends_the_limit(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"activities": [{"x": 1}]})

    assert client.get_recent_activity(limit=25) == [{"x": 1}]
    assert calls[0]["json"] == {"auth_token": "secret-token", "limit": 25}
    state["reply"] = Reply(400)
    with pytest.raises(BadAuthToken):
        client.get_recent_activity()


def test_logs_cap_the_line_count_and_pass_filters(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"logs": ["a"]})

    assert client.get_server_logs(lines=5000, search="boom", level="ERROR") == {"logs": ["a"]}
    assert client.get_instance_logs(lines=10)["logs"] == ["a"]
    assert calls[0]["json"] == {"auth_token": "secret-token", "lines": 1000, "search": "boom", "level": "ERROR"}
    assert "search" not in calls[1]["json"] and calls[1]["json"]["lines"] == 10


@pytest.mark.parametrize("status,error", [(400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError)])
def test_logs_error_mapping(sdk, status, error):
    client, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(error):
        client.get_server_logs()


def test_latest_release(sdk):
    client, _, state = sdk
    state["reply"] = Reply(200, {"release": {"tag": "v1"}})
    assert client.get_latest_release() == {"tag": "v1"}
    state["reply"] = Reply(404)
    assert "not yet available" in client.get_latest_release()["message"]


# ── updates ───────────────────────────────────────────────────────


def test_update_server_info_maps_aliases_and_drops_unknown_fields(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200)

    client.update_instance_info(instance_name="Home", instance_description="hi", bogus=1, is_private=True)

    assert calls[0]["method"] == "PUT"
    assert calls[0]["json"] == {"auth_token": "secret-token", "server_name": "Home", "server_description": "hi", "is_private": True}


def test_update_server_info_needs_at_least_one_valid_field(sdk):
    client, calls, _ = sdk
    with pytest.raises(ValueError, match="No valid fields"):
        client.update_server_info(bogus=1)
    assert calls == []


@pytest.mark.parametrize("status,error", [(400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError)])
def test_update_server_info_error_mapping(sdk, status, error):
    client, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(error):
        client.update_server_info(server_name="x")


def test_update_server_look_validates_before_sending(sdk):
    client, calls, _ = sdk
    with pytest.raises(ValueError):
        client.update_server_look()
    with pytest.raises(ValueError, match="not colour"):
        client.update_server_look(colour="red")
    assert calls == []


def test_update_server_look_returns_the_whole_look(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"look": {"tone": "sky", "icon_style": "crop"}})

    assert client.update_server_look(tone="sky") == {"tone": "sky", "icon_style": "crop"}
    assert calls[0]["json"] == {"auth_token": "secret-token", "look": {"tone": "sky"}}
    assert calls[0]["url"].endswith("/api/v1/system/server-look") or "look" in calls[0]["url"] or "appearance" in calls[0]["url"]


@pytest.mark.parametrize("status,error", [(401, BadAuthToken), (403, NotAnAdminOrServerOwner), (422, ServerError)])
def test_update_server_look_error_mapping(sdk, status, error):
    client, _, state = sdk
    state["reply"] = Reply(status, {"message": "bad tone"})
    with pytest.raises(error):
        client.update_server_look(tone="nope")


# ── charts ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "method,key",
    [
        ("get_user_registration_chart", "user_registrations"),
        ("get_message_activity_chart", "message_activity"),
        ("get_online_users_chart", "online_users"),
        ("get_channel_creation_chart", "channel_creation"),
    ],
)
def test_period_charts_send_the_period_only_when_given(sdk, method, key):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"chart_data": {"points": [1]}, key: {"points": [1]}})

    getattr(client, method)()
    getattr(client, method)("weekly")

    assert "period" not in calls[0]["json"] and calls[1]["json"]["period"] == "weekly"


@pytest.mark.parametrize("method", ["get_user_registration_chart", "get_message_activity_chart", "get_online_users_chart", "get_channel_creation_chart", "get_user_status_chart"])
@pytest.mark.parametrize("status,error", [(400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError)])
def test_a_refused_chart_is_an_error_not_empty_data(sdk, method, status, error):
    client, _, state = sdk
    state["reply"] = Reply(status)

    with pytest.raises(error):
        getattr(client, method)()


def test_stats_and_recent_activity_report_a_server_failure(sdk):
    client, _, state = sdk
    state["reply"] = Reply(500)
    with pytest.raises(ServerError):
        client.get_server_stats()
    with pytest.raises(ServerError):
        client.get_recent_activity()


# ── uploads ───────────────────────────────────────────────────────


def test_uploading_a_missing_file_fails_before_any_request(sdk, tmp_path):
    client, calls, _ = sdk
    with pytest.raises(FileNotFoundError):
        client.upload_server_avatar(str(tmp_path / "nope.png"))
    with pytest.raises(FileNotFoundError):
        client.upload_server_banner(str(tmp_path / "nope.png"))
    assert calls == []


@pytest.mark.parametrize("method,key", [("upload_server_avatar", "avatar_url"), ("upload_instance_avatar", "avatar_url"), ("upload_server_banner", "banner_url"), ("upload_instance_banner", "banner_url")])
def test_uploads_send_the_file_and_token_and_return_the_url(sdk, tmp_path, method, key):
    client, calls, state = sdk
    picture = tmp_path / "pic.png"
    picture.write_bytes(b"png")
    state["reply"] = Reply(201, {key: "/storage/pic.png"})

    assert getattr(client, method)(str(picture)) == "/storage/pic.png"
    assert calls[0]["data"] == {"auth_token": "secret-token"} and list(calls[0]["files"]) in (["avatar"], ["banner"])


@pytest.mark.parametrize("method", ["upload_server_avatar", "upload_server_banner"])
@pytest.mark.parametrize("status,error", [(400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError)])
def test_upload_error_mapping(sdk, tmp_path, method, status, error):
    client, _, state = sdk
    picture = tmp_path / "pic.png"
    picture.write_bytes(b"png")
    state["reply"] = Reply(status)

    with pytest.raises(error):
        getattr(client, method)(str(picture))


def test_every_route_attribute_points_at_a_real_route():
    paths = {r.api_route for r in system_routes}
    for name in ROUTE_ATTRS:
        assert getattr(System, name).api_route in paths
