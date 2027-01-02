from __future__ import annotations

__all__ = [
    "Federation",
    "FederationOptions",
]

import asyncio
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import requests

from pypufferblow.encryption import (
    Device,
    DeviceKeys,
    KeyStore,
    check_device,
    now,
    open_file,
    open_message,
    safety_number,
    seal_file,
    seal_message,
    signed_by,
)
from pypufferblow.exceptions import (
    BadAuthToken,
    DeviceNotListed,
    EncryptionUnavailable,
    FileNotFound,
    InvalidPeerValue,
    NotAnAdminOrServerOwner,
    PeerAlreadyExists,
    PeerNotFound,
    ServerError,
)
from pypufferblow.logging_utils import get_sdk_logger
from pypufferblow.models.options_model import OptionsModel
from pypufferblow.models.route_model import Route
from pypufferblow.routes import (
    base_route,
    direct_messages_routes,
    federation_routes,
    identity_keys_base_route,
    storage_base_route,
)

#: Where the private keys are kept, unless ``keys_dir`` says otherwise.
DEFAULT_KEYS_DIR = "~/.pufferblow/sdk-keys"


class Federation:
    """
    Federation API wrapper for ActivityPub follow and cross-instance direct messages.

    These operations are always performed through the authenticated home
    instance, which acts as the local authority for federation.
    """

    API_ROUTES: list[Route] = [*federation_routes, *direct_messages_routes]
    FOLLOW_REMOTE_API_ROUTE: Route = federation_routes[0]
    PEERS_API_ROUTE: Route = federation_routes[1]
    MODE_API_ROUTE: Route = federation_routes[2]
    PEER_API_ROUTE: Route = federation_routes[3]
    PEER_STATUS_API_ROUTE: Route = federation_routes[4]
    PEER_POLICY_API_ROUTE: Route = federation_routes[5]
    PEER_REFRESH_API_ROUTE: Route = federation_routes[6]
    PEERS_IMPORT_API_ROUTE: Route = federation_routes[7]
    SEND_DIRECT_MESSAGE_API_ROUTE: Route = direct_messages_routes[0]
    LOAD_DIRECT_MESSAGES_API_ROUTE: Route = direct_messages_routes[1]
    DIRECT_MESSAGE_KEYS_API_ROUTE: Route = direct_messages_routes[2]

    def __init__(self, options: FederationOptions) -> None:
        """Initialize the instance."""
        self.options = options
        self.host = options.host
        self.port = options.port
        self.instance = options.instance_url
        self.instance_url = options.instance_url
        self.auth_token = options.auth_token
        self.logger = get_sdk_logger("federation")
        self._store: KeyStore | None = None
        #: The message each opened body was found in, by conversation, author and the body's own id.
        self._places: dict[tuple[str, str, str], str | None] = {}

    # -- peers (admins and the owner) --------------------------------

    def _check_peer(self, response, host: str | None = None) -> None:
        """Turn a refusal into the exception that says what was wrong (never quoting the token)."""
        status = response.status_code
        if status < 400:
            return
        if status == 403:
            raise NotAnAdminOrServerOwner("Operation not permitted for this account.")
        if status == 404:
            raise PeerNotFound(f"{host or 'That instance'} is not a peer.")
        if status == 409:
            raise PeerAlreadyExists(f"{host or 'That instance'} is already a peer.")
        if status == 401:
            raise BadAuthToken("The instance rejected the auth token (it is missing, malformed or expired).")
        if status in (400, 422):
            try:
                details = response.json().get("details") or {}
            except Exception:
                details = {}
            raise InvalidPeerValue("The instance rejected the value.", details.get("field"))
        raise ValueError(f"The instance answered {status}.")

    def list_peers(self) -> dict:
        """The federation mode, how many peers are in each status, and every peer: ``{mode, modes, counts, peers}``."""
        response = requests.get(self.PEERS_API_ROUTE.api_route, params={"auth_token": self.auth_token})
        self._check_peer(response)
        body = response.json()
        return {key: body.get(key) for key in ("mode", "modes", "counts", "peers")}

    def set_federation_mode(self, mode: str) -> str:
        """Set the mode: ``open``, ``allowlist`` or ``closed``."""
        response = requests.put(self.MODE_API_ROUTE.api_route, json={"auth_token": self.auth_token, "mode": mode})
        self._check_peer(response)
        return response.json().get("mode", mode)

    def add_peer(self, host: str, status: str = "federating") -> dict:
        """Add an instance by hand. ``PeerAlreadyExists`` if it is already a peer."""
        response = requests.post(self.PEERS_API_ROUTE.api_route, json={"auth_token": self.auth_token, "host": host, "status": status})
        self._check_peer(response, host)
        return response.json().get("peer", {})

    def set_peer_status(self, host: str, status: str) -> dict:
        """Accept (``federating``), ``limited``, ``blocked`` or ``pending`` for a peer."""
        response = requests.put(self.PEER_STATUS_API_ROUTE.api_route.format(host=host), json={"auth_token": self.auth_token, "status": status})
        self._check_peer(response, host)
        return response.json().get("peer", {})

    def block_peer(self, host: str) -> dict:
        return self.set_peer_status(host, "blocked")

    def accept_peer(self, host: str) -> dict:
        return self.set_peer_status(host, "federating")

    def set_peer_policy(self, host: str, **switches: bool) -> dict:
        """Set some of a peer's switches by hand: ``media``, ``voice``, ``discover`` (True or False)."""
        response = requests.put(self.PEER_POLICY_API_ROUTE.api_route.format(host=host), json={"auth_token": self.auth_token, "policy": switches})
        self._check_peer(response, host)
        return response.json().get("peer", {})

    def remove_peer(self, host: str) -> None:
        """Forget a peer."""
        response = requests.delete(self.PEER_API_ROUTE.api_route.format(host=host), params={"auth_token": self.auth_token})
        self._check_peer(response, host)

    def refresh_peer(self, host: str) -> dict | None:
        """Ask the peer what it is (software, version, users). The peer, or None if it said nothing usable."""
        response = requests.post(self.PEER_REFRESH_API_ROUTE.api_route.format(host=host), json={"auth_token": self.auth_token})
        self._check_peer(response, host)
        body = response.json()
        return body.get("peer") if body.get("found") else None

    def import_peers(self, hosts: list[str], status: str = "blocked") -> dict:
        """Add up to 500 hosts with one status (a shared blocklist). ``{added, skipped, invalid}``."""
        response = requests.post(self.PEERS_IMPORT_API_ROUTE.api_route, json={"auth_token": self.auth_token, "hosts": list(hosts), "status": status})
        self._check_peer(response)
        body = response.json()
        return {key: body.get(key, []) for key in ("added", "skipped", "invalid")}

    def follow_remote_account(self, remote_handle: str) -> dict:
        """
        Follow a remote ActivityPub account (`user@domain`) through the home instance.
        """
        self.logger.info(
            "Following remote account handle=%s via home instance=%s",
            remote_handle,
            self.instance_url,
        )
        payload = {
            "auth_token": self.auth_token,
            "remote_handle": remote_handle,
        }
        response = requests.post(self.FOLLOW_REMOTE_API_ROUTE.api_route, json=payload)
        if response.status_code >= 400:
            raise Exception(
                f"Federation follow failed ({response.status_code}): {response.text}"
            )
        self.logger.info("Followed remote account handle=%s", remote_handle)
        return response.json()

    async def follow_remote_account_async(self, remote_handle: str) -> dict:
        return await asyncio.to_thread(self.follow_remote_account, remote_handle)

    # -- direct messages ----------------------------------------------

    def send_direct_message(
        self,
        peer: str,
        message: str,
        sent_at: str | None = None,
        attachments: list[str] | None = None,
        *,
        files: list[str | Path] | None = None,
        encrypt: bool | None = True,
    ) -> dict:
        """
        Send a direct message to a local user or remote ActivityPub handle
        through the home instance.

        It is end-to-end encrypted, and not sent when it can't be, unless ``encrypt`` allows that. The result's
        ``encrypted`` says whether it was.

        Args:
            files: Paths of files to send. They are encrypted too, but sent as they are: unlike the app, this does
                not take the place or camera out of a picture.
            attachments: Addresses of files that are already on the instance. The instance can read those, so they
                can't go in an encrypted message.
            encrypt: True, the default, to send it encrypted or not at all. None to also send it, unencrypted and
                with a warning in the log, to someone who never had keys. False to send it unencrypted to anyone.

        Raises:
            EncryptionUnavailable: It should be encrypted and can't be. Nothing was sent.
        """
        self.logger.info(
            "Sending direct message peer=%s via home instance=%s attachments=%s",
            peer,
            self.instance_url,
            len(attachments or []) + len(files or []),
        )
        devices = None if encrypt is False else self._devices_to_write_to(peer, required=encrypt is True)
        payload: dict = {"auth_token": self.auth_token, "peer": peer, "sent_at": sent_at}
        if devices:
            if attachments:
                raise EncryptionUnavailable("Files that are already on the instance can't go in an encrypted message. Pass their paths as files=[...].")
            uploaded = [self._upload(path, encrypted=True) for path in files or []]
            body = {"id": str(uuid4()), "sent_at": now(), "text": message, "files": [described for _, described in uploaded]}
            store = self._key_store()
            payload |= {
                "message": "",
                "encrypted": seal_message(body, devices.conversation, store.device, devices.everyone),
                "attachments": [attachment for attachment, _ in uploaded],
            }
        else:
            uploaded = [self._upload(path, encrypted=False) for path in files or []]
            payload |= {"message": message, "attachments": [*(attachments or []), *(attachment for attachment, _ in uploaded)]}
        response = requests.post(
            self.SEND_DIRECT_MESSAGE_API_ROUTE.api_route, json=payload
        )
        if response.status_code >= 400:
            raise Exception(
                f"Direct message send failed ({response.status_code}): {response.text}"
            )
        self.logger.debug("Sent direct message peer=%s length=%s", peer, len(message))
        return {**response.json(), "encrypted": devices is not None}

    async def send_direct_message_async(
        self,
        peer: str,
        message: str,
        sent_at: str | None = None,
        attachments: list[str] | None = None,
        *,
        files: list[str | Path] | None = None,
        encrypt: bool | None = True,
    ) -> dict:
        return await asyncio.to_thread(
            self.send_direct_message,
            peer,
            message,
            sent_at,
            attachments,
            files=files,
            encrypt=encrypt,
        )

    def load_direct_messages(
        self, peer: str, page: int = 1, messages_per_page: int = 20
    ) -> dict:
        """
        Load direct message conversation with a local or remote peer through the
        home instance.

        Encrypted messages are opened: ``message`` is their text and ``files`` what was sent with them (see
        :meth:`download_file`). Their ``encryption`` is ``"open"``, or says why there is no text:

        - ``"unreadable"``: not encrypted for this device, as with everything from before it was registered
        - ``"unverified"``: it can't be shown that the person wrote it, so don't act on it
        - ``"waiting"``: their instance didn't say which devices are theirs; load again later

        A message without ``encryption`` was not encrypted: the instances could read it, and could have changed it.
        """
        self.logger.debug(
            "Loading direct messages peer=%s page=%s messages_per_page=%s",
            peer,
            page,
            messages_per_page,
        )
        params = {
            "auth_token": self.auth_token,
            "peer": peer,
            "page": page,
            "messages_per_page": messages_per_page,
        }
        response = requests.get(self.LOAD_DIRECT_MESSAGES_API_ROUTE.api_route, params=params)
        if response.status_code >= 400:
            raise Exception(
                f"Direct message load failed ({response.status_code}): {response.text}"
            )
        loaded = response.json()
        messages = loaded.get("messages", [])
        self.logger.info("Loaded %s direct messages for peer=%s", len(messages), peer)
        for message in messages:
            if message.get("encrypted"):
                self._open(message, loaded.get("conversation_id"), peer)
        return loaded

    async def load_direct_messages_async(
        self,
        peer: str,
        page: int = 1,
        messages_per_page: int = 20,
    ) -> dict:
        return await asyncio.to_thread(
            self.load_direct_messages,
            peer,
            page,
            messages_per_page,
        )

    def download_file(self, file: dict) -> bytes:
        """The contents of one of the ``files`` of a message from :meth:`load_direct_messages`.

        Raises:
            ValueError: It is damaged, or not the file the message is about.
        """
        url = urljoin(f"{self.instance_url}/", file["url"])
        if not url.startswith(f"{self.instance_url}/"):
            raise ValueError("The file is not on this instance.")
        response = requests.get(url)
        if response.status_code == 404:
            raise FileNotFound("The file is not there any more.")
        if response.status_code >= 400:
            raise ServerError(f"The instance answered {response.status_code}.")
        return open_file(response.content, file["key"])

    async def download_file_async(self, file: dict) -> bytes:
        return await asyncio.to_thread(self.download_file, file)

    def register_device(self, again: bool = False) -> str:
        """
        Put this device on the account's list, so that direct messages are encrypted for it from now on. Sending and
        loading do it too, but what was sent before can't be read: call it when your program first starts.

        Args:
            again: Also if it was on the list before and someone removed it.

        Returns:
            The id of the device's key, which the app shows under Settings, Security.

        Raises:
            DeviceNotListed: The account has ten devices already.
        """
        store = self._key_store()
        if store.registered and not again:
            return store.device.key_id
        response = requests.put(
            f"{self.instance_url}{identity_keys_base_route}",
            json={
                "auth_token": self.auth_token,
                "public_key": store.device.keys.public_key,
                "label": "Python SDK",
                "encryption_key": store.device.keys.encryption_key,
                "encryption_signature": store.device.encryption_signature,
            },
        )
        if response.status_code == 409:
            raise DeviceNotListed("The account has ten devices already. Remove one in the app, under Settings, Security.")
        if response.status_code >= 400:
            raise ServerError(f"Could not register the device: the instance answered {response.status_code}.")
        store.registered = True
        store.save()
        return store.device.key_id

    async def register_device_async(self, again: bool = False) -> str:
        return await asyncio.to_thread(self.register_device, again)

    def safety_number(self, peer: str) -> str:
        """Twelve groups of digits. If the other person's app shows the same, no one is in between."""
        devices = self._devices_to_write_to(peer, required=True)
        return safety_number(devices.conversation, [d.key_id for d in devices.mine], [d.key_id for d in devices.theirs])

    async def safety_number_async(self, peer: str) -> str:
        return await asyncio.to_thread(self.safety_number, peer)

    # -- encryption ---------------------------------------------------

    def _user_id(self) -> str:
        if not self.options.user_id:
            response = requests.post(f"{self.instance_url}{base_route}/users/profile", json={"auth_token": self.auth_token})
            if response.status_code >= 400:
                raise BadAuthToken("The instance did not say whose auth token this is.")
            self.options.user_id = str(response.json()["user_data"]["user_id"])
        return self.options.user_id

    def _key_store(self) -> KeyStore:
        if self._store is None:
            account = re.sub(r"[^\w.-]", "_", f"{urlparse(self.instance_url).netloc}-{self._user_id()}")
            self._store = KeyStore.open(Path(self.options.keys_dir).expanduser() / f"{account}.json")
        return self._store

    def _ask_for_devices(self, peer: str) -> _Devices | None:
        """Both people's devices as the servers list them now, or None if the instance has no encrypted messages."""
        params = {"auth_token": self.auth_token, "peer": peer}
        response = requests.get(self.DIRECT_MESSAGE_KEYS_API_ROUTE.api_route, params=params)
        if response.status_code == 404 and not self._instance_encrypts():
            return None
        if response.status_code >= 400:
            raise EncryptionUnavailable(f"Could not ask which devices to encrypt for ({response.status_code}): {response.text}")
        answer = response.json()
        mine, theirs = ([d for d in map(check_device, answer.get(whose) or []) if d] for whose in ("mine", "theirs"))
        if answer.get("theirs") and not theirs:
            raise EncryptionUnavailable("The other person's keys don't check out, so nothing can be encrypted for them.")
        return _Devices(answer["conversation_id"], mine, theirs)

    def _instance_encrypts(self) -> bool:
        response = requests.get(f"{self.instance_url}{base_route}/system/server-info")
        if response.status_code >= 400:
            raise EncryptionUnavailable("Could not ask the instance whether it carries encrypted messages.")
        return response.json().get("server_info", {}).get("encrypted_direct_messages") is True

    def _learn_devices(self, peer: str) -> _Devices | None:
        """The same, after putting this device on the list if it never was. New devices are remembered and logged."""
        devices = self._ask_for_devices(peer)
        if devices is None:
            return None
        store = self._key_store()
        if not devices.lists(store.device) and not store.registered:
            self.register_device()
            devices = self._ask_for_devices(peer) or devices
        seen = store.theirs.setdefault(devices.conversation, {})
        changed = store.conversations.get(peer) != devices.conversation
        store.conversations[peer] = devices.conversation
        for whose, known, listed in (("your account", store.mine, devices.mine), (peer, seen, devices.theirs)):
            first = not known
            for device in listed:
                if device.key_id not in known:
                    known[device.key_id] = device.public_key
                    changed = True
                    if not first and device.key_id != store.device.key_id:
                        self.logger.warning("A device was added to %s (%s). It can read messages from now on.", whose, device.key_id)
        if changed:
            store.save()
        return devices

    def _devices_to_write_to(self, peer: str, *, required: bool) -> _Devices | None:
        """Whom to encrypt for, or None to send it unencrypted. Raises when it must not go out at all."""
        devices = self._learn_devices(peer)
        if devices is None or not devices.theirs:
            store = self._key_store()
            # Servers that could carry encrypted messages to them before are not taken at their word that they can't now.
            if store.theirs.get(store.conversations.get(peer, "")):
                raise EncryptionUnavailable(f"{peer} had devices that read encrypted messages before, and now none are listed.")
            if required:
                raise EncryptionUnavailable(f"{peer} can't read encrypted messages yet. Pass encrypt=None to send it unencrypted." if devices else "The instance doesn't carry encrypted messages yet. Pass encrypt=None to send it unencrypted.")
            self.logger.warning("The direct message to %s is not end-to-end encrypted: %s", peer, "they have no keys yet" if devices else "the instance is too old")
            return None
        if not devices.lists(self._key_store().device):
            raise DeviceNotListed("This device was removed from your account. Call register_device(again=True) to add it again.")
        return devices

    def _open(self, message: dict, conversation: str | None, peer: str) -> None:
        """Put the text and files of an encrypted message in place, or say why they can't be read."""
        sealed = message["encrypted"]
        message.update(message="", files=[], encryption="unverified")
        if not isinstance(sealed, dict) or not conversation or sealed.get("conversation") != conversation:
            return
        store = self._key_store()
        if store.device.key_id not in (sealed.get("keys") or {}):
            message["encryption"] = "unreadable"
            return
        author = str(message.get("sender_user_id"))

        # Yours must be signed by a device of yours, theirs by one of theirs.
        def signer() -> dict | None:
            if author != self._user_id():
                return store.theirs.get(conversation, {}).get(sealed.get("from"))
            return store.device.keys.public_key if sealed.get("from") == store.device.key_id else store.mine.get(sealed.get("from"))

        public_key = signer()
        if public_key is None:
            try:
                self._learn_devices(peer)
            except EncryptionUnavailable:
                message["encryption"] = "waiting"
                return
            public_key = signer()
        if public_key is None or not signed_by(sealed, public_key):
            return
        body = open_message(sealed, store.device)
        if body is None:
            message["encryption"] = "unreadable"
            return
        # One that turns up in a second place was put there by a server.
        name = (conversation, author, body["id"])
        if self._places.setdefault(name, message.get("message_id")) != message.get("message_id"):
            return
        urls = {a.get("filename"): a.get("url") for a in message.get("attachments") or [] if isinstance(a, dict)}
        files = [{**file, "url": urls[file["ref"]]} for file in body["files"] if urls.get(file["ref"])]
        message.update(message=body["text"], files=files, encryption="open")

    def _upload(self, path: str | Path, *, encrypted: bool) -> tuple[dict, dict]:
        """Upload a file. Returns what to tell the instance about it, and what to tell the other person."""
        path = Path(path)
        data = path.read_bytes()
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        ref, described = path.name, {}
        if encrypted:
            ref, size = str(uuid4()), len(data)
            data, key = seal_file(data)
            described = {"ref": ref, "name": path.name, "type": kind, "size": size, "key": key}
        response = requests.post(
            f"{self.instance_url}{storage_base_route}/upload",
            params={"auth_token": self.auth_token},
            files={"file": ("encrypted", data, "application/octet-stream") if encrypted else (path.name, data, kind)},
            data={"directory": "attachments", **({"encrypted": "true"} if encrypted else {})},
        )
        if response.status_code >= 400:
            raise ServerError(f"{path.name} could not be uploaded ({response.status_code}): {response.text}")
        return {"url": response.json()["url"], "filename": ref, **({"type": "encrypted"} if encrypted else {})}, described


@dataclass(frozen=True)
class _Devices:
    """The devices of the two people of a conversation."""

    conversation: str
    mine: list[DeviceKeys]
    theirs: list[DeviceKeys]

    def lists(self, device: Device) -> bool:
        return any(d.key_id == device.key_id for d in self.mine)

    @property
    def everyone(self) -> list[DeviceKeys]:
        return list({d.key_id: d for d in (*self.mine, *self.theirs)}.values())


class FederationOptions(OptionsModel):
    """
    Federation options.
    """

    def __init__(self, auth_token: str, user_id: str | None = None, keys_dir: str | Path | None = None, **kwargs) -> None:
        """
        Args:
            user_id: Whose token it is. Asked for when it is needed and not given.
            keys_dir: The folder for the private keys that open encrypted direct messages.
        """
        super().__init__(**kwargs)
        self.auth_token = auth_token
        self.user_id = user_id
        self.keys_dir = keys_dir or DEFAULT_KEYS_DIR
