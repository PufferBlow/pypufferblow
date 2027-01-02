"""Sending and reading encrypted direct messages, against a small stand-in for the instance."""

from __future__ import annotations

import json

import pytest

from pypufferblow.encryption import Device, open_message, seal_message
from pypufferblow.exceptions import DeviceNotListed, EncryptionUnavailable
from pypufferblow.federation import Federation, FederationOptions

CONVERSATION = "dm-1"


class Response:
    def __init__(self, payload: dict | None = None, status_code: int = 200, content: bytes = b"") -> None:
        self.status_code, self._payload, self.content = status_code, payload or {}, content
        self.text = json.dumps(self._payload)

    def json(self) -> dict:
        return json.loads(self.text)


def wire(device: Device) -> dict:
    keys = device.keys
    return {"key_id": keys.key_id, "public_key": keys.public_key, "encryption_key": keys.encryption_key, "encryption_signature": device.encryption_signature}


class Instance:
    def __init__(self) -> None:
        self.ben = Device.create()
        self.mine: list[dict] = []
        self.theirs: list[dict] = [wire(self.ben)]
        self.keys_status = 200
        self.full = False
        self.messages: list[dict] = []
        self.sent: list[dict] = []
        self.files: dict[str, bytes] = {}

    def get(self, url, params=None, **_):
        if url.endswith("/dms/keys"):
            return Response({"conversation_id": CONVERSATION, "mine": self.mine, "theirs": self.theirs}, self.keys_status)
        if url.endswith("/server-info"):
            return Response({"server_info": {}})
        if url.endswith("/dms/messages"):
            return Response({"conversation_id": CONVERSATION, "messages": self.messages})
        return Response(content=self.files[url.removeprefix("https://chat.example.org")])

    def put(self, url, json=None, **_):
        assert url.endswith("/identity-keys")
        if self.full:
            return Response(status_code=409)
        key = json["public_key"]
        self.mine.append({"key_id": _key_id(key), **{n: json[n] for n in ("public_key", "encryption_key", "encryption_signature")}})
        return Response({"created": True})

    def post(self, url, json=None, files=None, data=None, **_):
        if url.endswith("/storage/upload"):
            name = f"/storage/{len(self.files)}"
            self.files[name] = files["file"][1]
            assert data.get("encrypted") == "true" or files["file"][0] != "encrypted"
            return Response({"url": name})
        assert url.endswith("/dms/send")
        self.sent.append(json)
        return Response({"result": {"message_id": "m"}})

    def receive(self, message_id: str, author: str, sealed: dict | None, text: str = "a notice", attachments=()) -> None:
        self.messages.append({"message_id": message_id, "sender_user_id": author, "message": text, "attachments": list(attachments), **({"encrypted": sealed} if sealed else {})})


def _key_id(key: dict) -> str:
    from pypufferblow.encryption import _key_id as key_id

    return key_id(key)


@pytest.fixture
def instance(monkeypatch) -> Instance:
    import requests

    instance = Instance()
    for method in ("get", "put", "post"):
        monkeypatch.setattr(requests, method, getattr(instance, method))
    return instance


@pytest.fixture
def sdk(instance, tmp_path):
    """Makes the SDK of the same account, as on a restart of the program."""
    return lambda: Federation(FederationOptions(instance="https://chat.example.org", auth_token="t", user_id="me", keys_dir=tmp_path))


def test_a_message_and_its_files_are_encrypted_for_both_people(instance, sdk, tmp_path):
    (tmp_path / "tides.txt").write_text("low 14:10")
    fed = sdk()
    assert fed.send_direct_message("ben", "see the tides", files=[tmp_path / "tides.txt"])["encrypted"] is True
    [sent] = instance.sent
    assert "tides" not in json.dumps(sent) and b"14:10" not in b"".join(instance.files.values())
    assert set(sent["encrypted"]["keys"]) == {instance.ben.key_id, fed.register_device()}
    assert open_message(sent["encrypted"], instance.ben)["text"] == "see the tides"

    instance.receive("m1", "me", sent["encrypted"], attachments=sent["attachments"])
    [message] = sdk().load_direct_messages("ben")["messages"]  # a restart has the same keys
    assert (message["message"], message["encryption"]) == ("see the tides", "open")
    assert (message["files"][0]["name"], message["files"][0]["type"]) == ("tides.txt", "text/plain")
    assert fed.download_file(message["files"][0]) == b"low 14:10"


def test_what_cannot_be_read_or_trusted_says_so(instance, sdk):
    fed = sdk()
    fed.register_device()
    me, ben, eve = fed._key_store().device, instance.ben, Device.create()

    def seal(text, by=ben, conversation=CONVERSATION, to=None):
        return seal_message({"id": text, "sent_at": "", "text": text, "files": []}, conversation, by, [d.keys for d in to or (me, ben)])

    instance.receive("m1", "ben-id", seal("hello"))
    instance.receive("m2", "ben-id", seal("hello"))  # the same body again, in another message
    instance.receive("m3", "ben-id", seal("from eve", by=eve))
    instance.receive("m4", "me", seal("words in my mouth"))
    instance.receive("m5", "ben-id", seal("elsewhere", conversation="dm-2"))
    instance.receive("m6", "ben-id", seal("before my time", to=(ben,)))
    instance.receive("m7", "ben-id", None, "in the open")
    loaded = {m["message_id"]: (m["message"], m.get("encryption")) for m in fed.load_direct_messages("ben")["messages"]}
    assert loaded == {
        "m1": ("hello", "open"),
        **{m: ("", "unverified") for m in ("m2", "m3", "m4", "m5")},
        "m6": ("", "unreadable"),
        "m7": ("in the open", None),
    }


def test_someone_without_keys_is_written_to_in_the_open_only_when_allowed(instance, sdk, caplog):
    instance.theirs = []
    fed = sdk()
    with pytest.raises(EncryptionUnavailable, match="encrypt=None"):
        fed.send_direct_message("ben", "hi")
    assert instance.sent == []
    assert fed.send_direct_message("ben", "hi", encrypt=None)["encrypted"] is False
    assert instance.sent[0]["message"] == "hi"
    assert "not end-to-end encrypted" in caplog.text


@pytest.mark.parametrize("change", [{"theirs": []}, {"keys_status": 404}, {"keys_status": 502}])
def test_someone_who_had_keys_is_never_written_to_in_the_open(instance, sdk, change):
    sdk().send_direct_message("ben", "hi")
    for name, value in change.items():
        setattr(instance, name, value)
    with pytest.raises(EncryptionUnavailable):
        sdk().send_direct_message("ben", "a secret", encrypt=None)
    assert len(instance.sent) == 1


def test_a_removed_device_stays_off_until_it_is_added_again(instance, sdk):
    sdk().send_direct_message("ben", "hi")
    instance.mine.clear()
    fed = sdk()
    with pytest.raises(DeviceNotListed):
        fed.send_direct_message("ben", "hi")
    assert instance.mine == []
    fed.register_device(again=True)
    assert fed.send_direct_message("ben", "hi")["encrypted"] is True

    instance.full = True
    with pytest.raises(DeviceNotListed, match="ten devices"):
        fed.register_device(again=True)


def test_a_new_device_is_pointed_out(instance, sdk, caplog):
    sdk().send_direct_message("ben", "hi")
    assert "A device was added" not in caplog.text
    number = sdk().safety_number("ben")
    instance.theirs.append(wire(Device.create()))
    assert sdk().safety_number("ben") != number
    assert "A device was added to ben" in caplog.text


def test_files_the_instance_can_read_do_not_go_in_an_encrypted_message(instance, sdk):
    with pytest.raises(EncryptionUnavailable, match="files="):
        sdk().send_direct_message("ben", "look", attachments=["/storage/x"])
    assert sdk().send_direct_message("ben", "look", attachments=["/storage/x"], encrypt=False)["encrypted"] is False


def test_a_file_is_only_fetched_from_the_own_instance(sdk):
    for url in ("https://elsewhere.example/x", "//elsewhere.example/x", "https://chat.example.org.elsewhere.example/x"):
        with pytest.raises(ValueError):
            sdk().download_file({"url": url, "key": "k"})
