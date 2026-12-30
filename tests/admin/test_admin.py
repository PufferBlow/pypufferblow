from __future__ import annotations

import pytest

import pypufferblow.admin as admin_module
from pypufferblow.admin import Admin, AdminOptions
from pypufferblow.exceptions import BadAuthToken, IPSecurityError, NotAnAdminOrServerOwner
from pypufferblow.models.route_model import Route
from pypufferblow.routes import admin_routes

BASE = "https://chat.example.org"


class Reply:
    def __init__(self, status: int = 200, body: dict | None = None, text: str = "") -> None:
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

    monkeypatch.setattr(admin_module.requests, "post", post)
    client = Admin(AdminOptions(auth_token="secret-token", instance=BASE))
    for name, index in [
        ("LIST_BLOCKED_IPS_API_ROUTE", 0),
        ("BLOCK_IP_API_ROUTE", 1),
        ("UNBLOCK_IP_API_ROUTE", 2),
        ("BACKGROUND_TASKS_STATUS_API_ROUTE", 3),
        ("BACKGROUND_TASKS_RUN_API_ROUTE", 4),
    ]:
        setattr(client, name, Route(BASE + admin_routes[index].api_route, admin_routes[index].methods))
    return client, calls, state


def test_list_blocked_ips_posts_the_token_and_returns_the_list(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"blocked_ips": [{"ip": "203.0.113.7"}]})
    assert client.list_blocked_ips() == [{"ip": "203.0.113.7"}]
    assert calls[0]["url"] == BASE + "/api/v1/blocked-ips/list"
    assert calls[0]["json"] == {"auth_token": "secret-token"}


def test_a_missing_privilege_is_reported_as_not_an_admin(sdk):
    client, _, state = sdk
    state["reply"] = Reply(403)
    for call in (
        client.list_blocked_ips,
        lambda: client.block_ip("1.2.3.4", "x"),
        lambda: client.unblock_ip("1.2.3.4"),
        client.get_background_tasks_status,
        lambda: client.run_background_task("t"),
    ):
        with pytest.raises(NotAnAdminOrServerOwner):
            call()


def test_block_ip_sends_ip_and_reason(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(201)
    client.block_ip("203.0.113.7", "brute force")
    assert calls[0]["url"] == BASE + "/api/v1/blocked-ips/block"
    assert calls[0]["json"] == {"auth_token": "secret-token", "ip": "203.0.113.7", "reason": "brute force"}


def test_blocking_twice_is_an_ip_security_error(sdk):
    client, _, state = sdk
    state["reply"] = Reply(400, text="IP is already blocked")
    with pytest.raises(IPSecurityError, match="already blocked"):
        client.block_ip("1.2.3.4", "x")


def test_the_servers_invalid_ip_reply_becomes_a_value_error(sdk):
    client, _, state = sdk
    # The wording the server really sends for a malformed address.
    state["reply"] = Reply(400, text='{"message":"Value error, ip must be a valid IPv4 or IPv6 address"}')
    with pytest.raises(ValueError, match="Invalid IP address"):
        client.block_ip("nope", "x")


def test_a_bad_token_on_block_is_bad_auth_token(sdk):
    client, _, state = sdk
    state["reply"] = Reply(400, text="invalid auth token")
    with pytest.raises(BadAuthToken):
        client.block_ip("1.2.3.4", "x")


def test_unblock_maps_not_blocked_and_unexpected_statuses(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200)
    client.unblock_ip("1.2.3.4")
    assert calls[0]["json"] == {"auth_token": "secret-token", "ip": "1.2.3.4"}
    state["reply"] = Reply(400, text="IP is not blocked")
    with pytest.raises(IPSecurityError, match="not currently blocked"):
        client.unblock_ip("1.2.3.4")
    state["reply"] = Reply(500)
    with pytest.raises(IPSecurityError):
        client.unblock_ip("1.2.3.4")


def test_list_blocked_ips_unexpected_status_is_an_ip_security_error(sdk):
    client, _, state = sdk
    state["reply"] = Reply(500)
    with pytest.raises(IPSecurityError):
        client.list_blocked_ips()
    state["reply"] = Reply(400)
    with pytest.raises(BadAuthToken):
        client.list_blocked_ips()


def test_background_task_status_returns_the_tasks(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200, {"tasks": {"cleanup": {"enabled": True}}})
    assert client.get_background_tasks_status() == {"cleanup": {"enabled": True}}
    assert calls[0]["url"] == BASE + "/api/v1/background-tasks/status"


def test_run_background_task_reports_success_and_maps_failures(sdk):
    client, calls, state = sdk
    state["reply"] = Reply(200)
    result = client.run_background_task("cleanup")
    assert result["status"] == "executed" and calls[0]["json"]["task_id"] == "cleanup"
    state["reply"] = Reply(400, text="task not found")
    with pytest.raises(ValueError, match="not found"):
        client.run_background_task("cleanup")
    state["reply"] = Reply(400, text="manager not initialized")
    with pytest.raises(IPSecurityError, match="not initialized"):
        client.run_background_task("cleanup")
    state["reply"] = Reply(500)
    with pytest.raises(IPSecurityError):
        client.run_background_task("cleanup")
