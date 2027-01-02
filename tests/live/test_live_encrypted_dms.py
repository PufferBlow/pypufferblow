"""Encrypted direct messages between two accounts of a real server."""

from __future__ import annotations

from uuid import uuid4

import pytest
import requests

from pypufferblow.client import Client, ClientOptions


@pytest.fixture
def people(server, tmp_path):
    info = requests.get(f"{server.url}/api/v1/system/server-info", timeout=30).json()["server_info"]
    if not info.get("encrypted_direct_messages"):
        pytest.skip("the server has no encrypted direct messages yet")

    def person(name: str) -> Client:
        client = Client(ClientOptions(instance=server.url, username=f"{name}{uuid4().hex[:8]}", password="a-long-password-1", keys_dir=tmp_path / name))
        client.users.sign_up()
        client.federation()
        return client

    return person("ada"), person("ben")


def test_two_people_write_to_each_other(server, people, tmp_path):
    ada, ben = people
    ben.federation.register_device()
    (tmp_path / "tides.txt").write_text("low 14:10")
    assert ada.federation.send_direct_message(ben.username, "see the tides 🌊", files=[tmp_path / "tides.txt"])["encrypted"] is True
    assert ben.federation.send_direct_message(ada.username, "thanks")["encrypted"] is True

    for reader, peer in ((ada, ben), (ben, ada)):
        messages = {m["message"]: m for m in reader.federation.load_direct_messages(peer.username)["messages"]}
        assert set(messages) == {"see the tides 🌊", "thanks"}
        assert {m["encryption"] for m in messages.values()} == {"open"}
        assert reader.federation.download_file(messages["see the tides 🌊"]["files"][0]) == b"low 14:10"
    assert ada.federation.safety_number(ben.username) == ben.federation.safety_number(ada.username)

    # What the server has says nothing of it.
    params = {"auth_token": ada.users.user.auth_token, "peer": ben.username}
    stored = requests.get(ada.federation.LOAD_DIRECT_MESSAGES_API_ROUTE.api_route, params=params, timeout=30)
    assert stored.ok and "see the tides" not in stored.text and "tides.txt" not in stored.text


def test_someone_without_keys_gets_it_in_the_open_when_allowed(people, tmp_path):
    ada, ben = people
    (tmp_path / "tides.txt").write_text("low 14:10")
    assert ada.federation.send_direct_message(ben.username, "hi", files=[tmp_path / "tides.txt"], encrypt=None)["encrypted"] is False
    [message] = ada.federation.load_direct_messages(ben.username)["messages"]
    assert message["message"] == "hi" and "encryption" not in message


def test_a_file_can_be_uploaded(people, tmp_path):
    (tmp_path / "tides.txt").write_text("low 14:10")
    assert people[0].storage().upload_file(str(tmp_path / "tides.txt"), "attachments").startswith("/storage/")
