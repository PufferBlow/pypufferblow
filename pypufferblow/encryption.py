"""
End-to-end encryption of direct messages.

The format is the server's ``docs/developer/encrypted-messages.md``; the app's side of it is in the client's
``src/features/dms/crypto/``. All three have to agree. :class:`~pypufferblow.federation.Federation` uses this to send
and read direct messages, so there is normally no need to call it yourself.
"""

from __future__ import annotations

__all__ = [
    "Device",
    "DeviceKeys",
    "KeyStore",
    "check_device",
    "open_file",
    "open_message",
    "safety_number",
    "seal_file",
    "seal_message",
    "signed_by",
]

import base64
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_CURVE = ec.SECP256R1()
_COORDINATE = re.compile(r"[A-Za-z0-9_-]{43}")
#: Messages are filled up to a multiple of this, so that their size says little about them.
_PADDING = 256
#: The key it goes with is used once, so the nonce need not differ.
_ZERO_IV = bytes(12)
_PIECE = 1024 * 1024
_TAG = 16


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


# ── keys ─────────────────────────────────────────────────────────


def _jwk(key: ec.EllipticCurvePublicKey) -> dict:
    numbers = key.public_numbers()
    return {"kty": "EC", "crv": "P-256", "x": _encode(numbers.x.to_bytes(32, "big")), "y": _encode(numbers.y.to_bytes(32, "big"))}


def _public_key(point: dict) -> ec.EllipticCurvePublicKey:
    """Raises ``ValueError`` for a point that is not on the curve."""
    x, y = (int.from_bytes(_decode(point[axis]), "big") for axis in ("x", "y"))
    return ec.EllipticCurvePublicNumbers(x, y, _CURVE).public_key()


def _key_id(jwk: dict) -> str:
    return hashlib.sha256(_decode(jwk["x"]) + _decode(jwk["y"])).hexdigest()[:32]


def _statement(key_id: str, encryption_key: dict) -> bytes:
    """What an identity key signs about the encryption key of the same device."""
    return f"pufferblow-dm-device-v1\n{key_id}\n{encryption_key['x']}\n{encryption_key['y']}".encode()


def _verify(public_key: dict, text: bytes, signature: str) -> bool:
    try:
        raw = _decode(signature)
        if len(raw) != 64:
            return False
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        _public_key(public_key).verify(der, text, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False
    return True


@dataclass(frozen=True)
class DeviceKeys:
    """The public keys of someone's device, once :func:`check_device` has found that they belong together."""

    key_id: str
    public_key: dict
    encryption_key: dict


class Device:
    """The keys of one account on this computer: one to sign with, and one that messages to it are encrypted for."""

    def __init__(self, identity: ec.EllipticCurvePrivateKey, encryption: ec.EllipticCurvePrivateKey) -> None:
        self._identity = identity
        self._encryption = encryption
        public_key = _jwk(identity.public_key())
        self.keys = DeviceKeys(_key_id(public_key), public_key, _jwk(encryption.public_key()))
        self.encryption_signature = self.sign(_statement(self.key_id, self.keys.encryption_key))

    @classmethod
    def create(cls) -> Device:
        return cls(ec.generate_private_key(_CURVE), ec.generate_private_key(_CURVE))

    @property
    def key_id(self) -> str:
        return self.keys.key_id

    def sign(self, text: bytes) -> str:
        r, s = decode_dss_signature(self._identity.sign(text, ec.ECDSA(hashes.SHA256())))
        return _encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))

    def agree(self, point: dict) -> bytes:
        """The secret shared with whoever holds the private half of ``point``."""
        return self._encryption.exchange(ec.ECDH(), _public_key(point))

    def dump(self) -> dict:
        """The private keys. Whoever has these can read every message sent to this device."""
        return {name: _encode(key.private_numbers().private_value.to_bytes(32, "big")) for name, key in (("identity", self._identity), ("encryption", self._encryption))}

    @classmethod
    def load(cls, dumped: dict) -> Device:
        return cls(*(ec.derive_private_key(int.from_bytes(_decode(dumped[name]), "big"), _CURVE) for name in ("identity", "encryption")))


def check_device(wire: object) -> DeviceKeys | None:
    """A device as a server lists it, or None unless its id is that of its identity key and that key signed the other."""
    if not isinstance(wire, dict):
        return None
    jwks = []
    for name in ("public_key", "encryption_key"):
        jwk = wire.get(name)
        if not isinstance(jwk, dict) or jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
            return None
        if not all(isinstance(jwk.get(axis), str) and _COORDINATE.fullmatch(jwk[axis]) for axis in ("x", "y")):
            return None
        try:
            jwks.append(_jwk(_public_key(jwk)))
        except ValueError:
            return None
    public_key, encryption_key = jwks
    key_id, signature = _key_id(public_key), wire.get("encryption_signature")
    if key_id != wire.get("key_id") or not isinstance(signature, str):
        return None
    if not _verify(public_key, _statement(key_id, encryption_key), signature):
        return None
    return DeviceKeys(key_id, public_key, encryption_key)


def safety_number(conversation: str, mine: list[str], theirs: list[str]) -> str:
    """The digits both people see when they are shown the same devices. Takes the key ids of each person's devices."""
    first, second = sorted(",".join(sorted(ids)) for ids in (mine, theirs))
    digest = hashlib.sha512(f"pufferblow-dm-safety-v1\n{conversation}\n{first}\n{second}".encode()).digest()
    return " ".join(f"{int.from_bytes(digest[i * 5 : i * 5 + 5], 'big') % 100_000:05d}" for i in range(12))


# ── messages ─────────────────────────────────────────────────────


def _signed_text(sealed: dict) -> bytes:
    keys = sealed["keys"]
    return "\n".join(
        [
            "pufferblow-dm-v1",
            sealed["conversation"],
            sealed["from"],
            sealed["ephemeral"]["x"],
            sealed["ephemeral"]["y"],
            *(f"{key_id}:{keys[key_id]}" for key_id in sorted(keys)),
            sealed["iv"],
            sealed["body"],
        ]
    ).encode("utf-8", "replace")


def _body_context(conversation: str, sender: str) -> bytes:
    return f"pufferblow-dm-body-v1\n{conversation}\n{sender}".encode("utf-8", "replace")


def _wrapping_key(secret: bytes, conversation: str, key_id: str) -> AESGCM:
    """The key that the message's key is encrypted with for one device."""
    info = f"pufferblow-dm-key-v1\n{conversation}\n{key_id}".encode("utf-8", "replace")
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes(32), info=info).derive(secret))


def seal_message(body: dict, conversation: str, device: Device, recipients: list[DeviceKeys]) -> dict:
    """Encrypt ``{id, sent_at, text, files}`` for the devices in ``recipients``, signed by ``device``."""
    key, iv = os.urandom(32), os.urandom(12)
    # JSON may end in spaces, so that is what it is filled up with. There is always at least one.
    written = json.dumps({"v": 1, **body}, ensure_ascii=False).encode("utf-8", "replace")
    padded = written.ljust((len(written) // _PADDING + 1) * _PADDING)
    once = ec.generate_private_key(_CURVE)
    ephemeral = _jwk(once.public_key())
    sealed = {
        "v": 1,
        "conversation": conversation,
        "from": device.key_id,
        "ephemeral": {"x": ephemeral["x"], "y": ephemeral["y"]},
        "keys": {
            to.key_id: _encode(_wrapping_key(once.exchange(ec.ECDH(), _public_key(to.encryption_key)), conversation, to.key_id).encrypt(_ZERO_IV, key, None))
            for to in recipients
        },
        "iv": _encode(iv),
        "body": _encode(AESGCM(key).encrypt(iv, padded, _body_context(conversation, device.key_id))),
    }
    return {**sealed, "signature": device.sign(_signed_text(sealed))}


def _well_formed(sealed: object) -> bool:
    if not isinstance(sealed, dict) or sealed.get("v") != 1:
        return False
    ephemeral, keys = sealed.get("ephemeral"), sealed.get("keys")
    if not isinstance(ephemeral, dict) or not isinstance(keys, dict):
        return False
    texts = [*(sealed.get(name) for name in ("conversation", "from", "iv", "body", "signature")), ephemeral.get("x"), ephemeral.get("y"), *keys, *keys.values()]
    return all(isinstance(text, str) for text in texts)


def signed_by(sealed: object, public_key: dict) -> bool:
    """Whether the whole of it was signed with that identity key."""
    return _well_formed(sealed) and _verify(public_key, _signed_text(sealed), sealed["signature"])


def _file(value: object) -> dict | None:
    """What a message says about a file. Someone else's program wrote it, so nothing in it is taken for granted."""
    if not isinstance(value, dict) or not all(isinstance(value.get(name), str) for name in ("ref", "key", "name", "type")):
        return None
    size, description = value.get("size"), value.get("description")
    return {
        "ref": value["ref"],
        "key": value["key"],
        "name": value["name"][:255] or "file",
        "type": value["type"][:100].lower(),
        "size": size if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else 0,
        "description": description[:1000] if isinstance(description, str) and description else None,
    }


def open_message(sealed: object, device: Device) -> dict | None:
    """``{id, sent_at, text, files}``, or None if it was not encrypted for this device or is damaged.

    This does not say who wrote it: check that with :func:`signed_by` first.
    """
    if not _well_formed(sealed) or device.key_id not in sealed["keys"]:
        return None
    conversation = sealed["conversation"]
    try:
        unwrap = _wrapping_key(device.agree(sealed["ephemeral"]), conversation, device.key_id)
        key = unwrap.decrypt(_ZERO_IV, _decode(sealed["keys"][device.key_id]), None)
        opened = AESGCM(key).decrypt(_decode(sealed["iv"]), _decode(sealed["body"]), _body_context(conversation, sealed["from"]))
        body = json.loads(opened)
    except (InvalidTag, ValueError, RecursionError):
        return None
    if not isinstance(body, dict) or body.get("v") != 1 or not isinstance(body.get("id"), str):
        return None
    files = body.get("files")
    return {
        "id": body["id"],
        "sent_at": body["sent_at"] if isinstance(body.get("sent_at"), str) else "",
        "text": body["text"] if isinstance(body.get("text"), str) else "",
        "files": [f for f in map(_file, files[:100]) if f] if isinstance(files, list) else [],
    }


# ── files ────────────────────────────────────────────────────────


def _pieces(data: bytes, size: int) -> list[tuple[bytes, bytes, bytes]]:
    """Each piece with its nonce and mark. Numbered, and the last one marked, so that none can be left out or moved."""
    count = max(1, -(-len(data) // size))
    return [(data[i * size : (i + 1) * size], i.to_bytes(12, "big"), b"last" if i == count - 1 else b"more") for i in range(count)]


def seal_file(data: bytes) -> tuple[bytes, str]:
    """The encrypted file, and the key to put in the message."""
    key = os.urandom(32)
    cipher = AESGCM(key)
    return b"".join(cipher.encrypt(iv, piece, mark) for piece, iv, mark in _pieces(data, _PIECE)), _encode(key)


def open_file(sealed: bytes, key: str) -> bytes:
    """The file as it was. Raises ``ValueError`` if it is not whole, or not the one the key is for."""
    try:
        cipher = AESGCM(_decode(key))
        return b"".join(cipher.decrypt(iv, piece, mark) for piece, iv, mark in _pieces(sealed, _PIECE + _TAG))
    except InvalidTag:
        raise ValueError("The file is damaged, or is not the one the message is about.") from None


# ── what is kept ─────────────────────────────────────────────────


@dataclass
class KeyStore:
    """
    This device's private keys, and the devices it has seen of other people, in one file per account.

    Keep the file: without it the program is a new device, which cannot read what was sent before. Keep it private:
    whoever has it can read the account's direct messages. Only its owner may read it (mode 600).
    """

    path: Path
    device: Device
    #: Whether the server was told about the device. If it is not listed after that, someone removed it.
    registered: bool = False
    #: The devices seen of this account, ``{key id: public key}``. None is forgotten: what a removed one signed stays checkable.
    mine: dict[str, dict] = field(default_factory=dict)
    #: The same of the other person, by conversation.
    theirs: dict[str, dict[str, dict]] = field(default_factory=dict)
    #: The conversation with each person, as they were addressed.
    conversations: dict[str, str] = field(default_factory=dict)

    @classmethod
    def open(cls, path: Path) -> KeyStore:
        """The one at ``path``, made if there is none."""
        try:
            stored = json.loads(path.read_text())
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            store = cls(path, Device.create())
            # Two programs may start at once. The first one's keys are the ones that count.
            return store if store._write(replace=False) else cls.open(path)
        return cls(path, Device.load(stored["device"]), stored["registered"], stored["mine"], stored["theirs"], stored["conversations"])

    def save(self) -> None:
        self._write(replace=True)

    def _write(self, *, replace: bool) -> bool:
        content = {"device": self.device.dump(), "registered": self.registered, "mine": self.mine, "theirs": self.theirs, "conversations": self.conversations}
        # Written beside it first, so that a crash never leaves half a file. mkstemp makes it readable by its owner only.
        handle, beside = tempfile.mkstemp(dir=self.path.parent, prefix=".keys-")
        try:
            with os.fdopen(handle, "w") as file:
                json.dump(content, file)
            if replace:
                os.replace(beside, self.path)
                return True
            try:
                os.link(beside, self.path)  # unlike a rename, this fails if there is one already
            except FileExistsError:
                return False
            return True
        finally:
            Path(beside).unlink(missing_ok=True)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
