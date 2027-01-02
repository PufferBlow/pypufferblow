"""The encrypted message format, checked against a message the client made."""

from __future__ import annotations

import base64
import json
import stat
from pathlib import Path

import pytest

from pypufferblow.encryption import (
    Device,
    KeyStore,
    check_device,
    open_file,
    open_message,
    safety_number,
    seal_file,
    seal_message,
    signed_by,
)

FROM_THE_CLIENT = json.loads((Path(__file__).parents[1] / "fixtures" / "encrypted_message.json").read_text())
BODY = {"id": "b1", "sent_at": "2027-01-02T10:00:00.000Z", "text": "low tide", "files": []}


def wire(device: Device) -> dict:
    keys = device.keys
    return {"key_id": keys.key_id, "public_key": keys.public_key, "encryption_key": keys.encryption_key, "encryption_signature": device.encryption_signature}


def test_opens_what_the_client_wrote():
    device = Device.load(FROM_THE_CLIENT["device"])
    sender, message = check_device(FROM_THE_CLIENT["sender"]), FROM_THE_CLIENT["message"]
    assert sender and signed_by(message, sender.public_key)
    body = open_message(message, device)
    assert body["text"] == "low tide at 14:10 🌊"
    [file] = body["files"]
    assert (file["name"], file["type"], file["size"]) == ("tides.txt", "text/plain", 12)
    assert open_file(base64.b64decode(FROM_THE_CLIENT["file"]), file["key"]) == b"tide tables\n"


def test_has_the_same_safety_number_as_the_client():
    expected = FROM_THE_CLIENT["safety_number"]
    for mine, theirs in ((expected["mine"], expected["theirs"]), (expected["theirs"], expected["mine"][::-1])):
        assert safety_number(expected["conversation"], mine, theirs) == expected["number"]


def test_a_device_is_believed_only_if_its_keys_belong_together():
    ada, eve = Device.create(), Device.create()
    assert check_device(wire(ada)) == ada.keys
    swapped = {"encryption_key": eve.keys.encryption_key, "encryption_signature": eve.encryption_signature}
    for bad in ({**wire(ada), **swapped}, {**wire(ada), "encryption_key": eve.keys.encryption_key}, {**wire(eve), "key_id": ada.key_id}, {}, None, {**wire(ada), "encryption_signature": "é"}):
        assert check_device(bad) is None


def test_a_message_opens_on_the_devices_it_is_for_and_any_change_shows():
    ada, ben, eve = Device.create(), Device.create(), Device.create()
    sealed = seal_message(BODY, "dm-1", ada, [ada.keys, ben.keys])
    assert open_message(sealed, ada) == open_message(sealed, ben) == BODY
    assert open_message(sealed, eve) is None
    assert signed_by(sealed, ada.keys.public_key) and not signed_by(sealed, eve.keys.public_key)
    for change in ({"conversation": "dm-2"}, {"body": sealed["body"] + "AA"}, {"iv": "AAAAAAAAAAAAAAAA"}, {"from": eve.key_id}, {"conversation": "\ud800"}, {"keys": None}):
        assert not signed_by({**sealed, **change}, ada.keys.public_key)
        open_message({**sealed, **change}, ben)  # never raises


def test_a_message_says_little_about_its_length():
    ada = Device.create()
    sizes = {len(seal_message({**BODY, "text": text}, "dm-1", ada, [ada.keys])["body"]) for text in ("hi", "a somewhat longer answer")}
    assert len(sizes) == 1


@pytest.mark.parametrize("size", [0, 5, 1024 * 1024, 2 * 1024 * 1024 + 1])
def test_a_file_comes_back_whole_or_not_at_all(size):
    data = bytes(size)
    sealed, key = seal_file(data)
    assert open_file(sealed, key) == data
    for bad in (sealed[:-1], sealed + b"x", sealed[1024 * 1024 + 16 :] if size > 1024 * 1024 else b""):
        with pytest.raises(ValueError):
            open_file(bad, key)


def test_keys_are_kept_for_their_owner_only(tmp_path):
    path = tmp_path / "keys" / "account.json"
    store = KeyStore.open(path)
    store.registered = True
    store.theirs["dm-1"] = {"id": store.device.keys.public_key}
    store.save()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    again = KeyStore.open(path)
    assert (again.device.keys, again.registered, again.theirs) == (store.device.keys, True, store.theirs)
    assert [p.name for p in path.parent.iterdir()] == ["account.json"]
