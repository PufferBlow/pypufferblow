
from __future__ import annotations


__all__ = [
    "Channels",
]

import asyncio
import requests

from pypufferblow.logging_utils import get_sdk_logger

# Routes
from pypufferblow.routes import channels_routes, storage_routes

# Exceptions
from pypufferblow.exceptions import (
    BadAuthToken,
    NotAnAdminOrServerOwner,
    ChannelNameAlreadyExists,
    ChannelNotFound,
    CategoryNameAlreadyExists,
    CategoryNotFound,
    PinLimitReached,
    UserNotFound,
    FaildToRemoveUserFromChannelUserIsAdmin,
    ExceededMaxMessagesPerPage,
    MessageIsTooLong,
    MessageNotFound
)

# Models
from pypufferblow.models.route_model import Route
from pypufferblow.models.user_model import UserModel
from pypufferblow.models.options_model import OptionsModel
from pypufferblow.models.channel_model import ChannelModel
from pypufferblow.models.message_model import MessageModel

# Channels types
PRIVATE_CHANNEL: int = 0x001
PUBLIC_CHANNEL: int = 0x002

def _detail(response) -> str:
    """The server's error detail as text; an error body without one (or without JSON) gives an empty string."""
    try:
        return str(response.json().get("detail") or "")
    except ValueError:
        return ""


class Channels:
    """
    The underline class for managing the channels routes.
    
    Attributes:
        API_ROUTES (list[Route]): The list of the API routes.
        LIST_CHANNELS_API_ROUTE (Route): The list channels API route.
        CREATE_CHANNEL_API_ROUTE (Route): The create channel API route.
        DELETE_CHANNEL_API_ROUTE (Route): The delete channel API route.
        ADD_USER_TO_CHANNEL_API_ROUTE (Route): The add user to channel API route.
        REMOVE_USER_FROM_CHANNEL_API_ROUTE (Route): The remove user from channel API route.
        LOAD_MESSAGES_API_ROUTE (Route): The load messages API route.
        SEND_MESSAGE_API_ROUTE (Route): The send message API route.
        MARK_MESSAGE_AS_READ_API_ROUTE (Route): The mark message as read API route.
    """
    API_ROUTES: list[Route] = channels_routes
    STORAGE_API_ROUTES: list[Route] = storage_routes

    LIST_CHANNELS_API_ROUTE: Route = channels_routes[0]
    CREATE_CHANNEL_API_ROUTE: Route = channels_routes[1]
    DELETE_CHANNEL_API_ROUTE: Route = channels_routes[2]
    ADD_USER_TO_CHANNEL_API_ROUTE: Route = channels_routes[3]
    REMOVE_USER_FROM_CHANNEL_API_ROUTE: Route = channels_routes[4]
    LOAD_MESSAGES_API_ROUTE: Route = channels_routes[5]
    SEND_MESSAGE_API_ROUTE: Route = channels_routes[6]
    MARK_MESSAGE_AS_READ_API_ROUTE: Route = channels_routes[7]
    UPDATE_CHANNEL_API_ROUTE: Route = channels_routes[8]
    CATEGORIES_API_ROUTE: Route = channels_routes[9]
    CATEGORY_ORDER_API_ROUTE: Route = channels_routes[10]
    CATEGORY_API_ROUTE: Route = channels_routes[11]
    PINS_API_ROUTE: Route = channels_routes[12]
    PIN_API_ROUTE: Route = channels_routes[13]

    STORAGE_UPLOAD_API_ROUTE: Route = storage_routes[0]
    
    def __init__(self, options: ChannelsOptions) ->None:
        """
        Initialize the Channels object with the given options.

        Args:
            options (ChannelsOptions): The options for the Channels object, including host, port, username, and password.
        """
        self.host = options.host
        self.port = options.port
        self.instance = options.instance_url
        self.instance_url = options.instance_url
        self.username = options.username
        self.password = options.password
        self.logger = get_sdk_logger("channels")
        
        self.user = options.user
    
    def list_channels(self) -> list[ChannelModel]:
        """
        List the channels.
        
        Args:
            None.
        
        Returns:
            list[ChannelModel]: A list of ChannelModel objects.
        """
        self.logger.debug("Listing channels on home instance=%s", self.instance_url)
        payload = {
            "auth_token": self.user.auth_token
        }
        
        response = requests.post(
            self.LIST_CHANNELS_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
        channels = response.json().get("channels")
        channels = [ChannelModel().parse_json(channel) for channel in channels]
        self.logger.info("Listed %s channels on home instance=%s", len(channels), self.instance_url)
        
        return channels

    async def list_channels_async(self) -> list[ChannelModel]:
        return await asyncio.to_thread(self.list_channels)
    
    def get_channel_info(self, channel_id: str) -> ChannelModel:
        """
        Get the channel info.

        Args:
            channel_id (str): The channel's id.

        Returns:
            ChannelModel: A ChannelModel object containing the channel info.

        Example:
            .. code-block:: python

                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> channel = client.channels.get_channel_info(channel_id)
        """
        self.logger.debug(
            "Fetching channel info channel_id=%s instance=%s",
            channel_id,
            self.instance_url,
        )
        payload = {
            "auth_token": self.user.auth_token
        }

        response = requests.post(
            self.LIST_CHANNELS_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        elif response.status_code == 404:
            raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")

        channels = response.json().get("channels")
        for channel_data in channels:
            channel = ChannelModel().parse_json(channel_data)
            if channel.channel_id == channel_id:
                self.logger.debug(
                    "Fetched channel info channel_id=%s channel_name=%s",
                    channel.channel_id,
                    channel.channel_name,
                )
                return channel

        raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")

    async def get_channel_info_async(self, channel_id: str) -> ChannelModel:
        return await asyncio.to_thread(self.get_channel_info, channel_id)
    
    def create_channel(self, channel_name: str, is_private: bool | None = False) -> ChannelModel:
        """
        Create a new channel.

        Args:
            channel_name (str): The channel's name.
            is_private (bool, default: False): The channel's type.

        Returns:
            ChannelModel: The created channel.

        Example:
            .. code-block:: python

                >>> channel = client.channels.create_channel(
                ...    "general"
                ... )
        """
        payload = {
            "channel_name": channel_name,
            "is_private": is_private,
            "auth_token": self.user.auth_token
        }
        
        if not self.user.is_admin and not self.user.is_server_owner:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")

        response = requests.post(
            self.CREATE_CHANNEL_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code == 403:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
        elif response.status_code == 409:
            raise ChannelNameAlreadyExists(f"The provided channel name '{channel_name}' already existrs. Please change it and try again.")
        elif response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
        channel_data = response.json().get("channel_data")
        channel = ChannelModel().parse_json(channel_data)

        return channel
    
    # ── organisation: topic, categories, pins ──────────────────

    def _check(self, response, *, what: str = "channel") -> None:
        """Turn a refusal into the exception that says what was wrong (never quoting the token)."""
        status = response.status_code
        if status < 400:
            return
        if status == 403:
            raise NotAnAdminOrServerOwner("Operation not permitted for this account.")
        if status == 404:
            if what == "category":
                raise CategoryNotFound("That category does not exist.")
            if what == "message":
                raise MessageNotFound("That message is not in this channel.")
            raise ChannelNotFound("That channel does not exist.")
        if status == 409:
            if what == "pin":
                raise PinLimitReached("This channel already has the most pins it can hold. Unpin one first.")
            raise CategoryNameAlreadyExists("A category with that name already exists.")
        if status in (400, 401):
            raise BadAuthToken("The instance rejected the auth token (it is missing, malformed or expired).")
        raise ValueError(f"The instance answered {status}.")

    def update_channel(self, channel_id: str, **fields) -> dict:
        """
        Change a channel's ``channel_name``, ``is_private``, ``topic``, ``category_id`` or ``position``.

        Only the fields given change. ``topic=""`` clears the topic and ``category_id=None`` takes the
        channel out of its category. Needs the ``edit_channels`` privilege.

        Returns:
            dict: The channel as the instance now has it.
        """
        allowed = {"channel_name", "is_private", "topic", "category_id", "position"}
        unknown = set(fields) - allowed
        if unknown:
            raise TypeError(f"Unknown channel field(s): {sorted(unknown)}")
        payload = {"auth_token": self.user.auth_token, **fields}
        response = requests.put(self.UPDATE_CHANNEL_API_ROUTE.api_route.format(channel_id=channel_id), json=payload)
        if response.status_code == 404 and "category_id" in fields and fields["category_id"]:
            raise CategoryNotFound(f"The category '{fields['category_id']}' does not exist.")
        self._check(response)
        return response.json().get("channel_data", {})

    def list_categories(self) -> list[dict]:
        """The channel categories, in order: ``{category_id, name, position}``."""
        response = requests.get(self.CATEGORIES_API_ROUTE.api_route, params={"auth_token": self.user.auth_token})
        self._check(response)
        return response.json().get("categories", [])

    def create_category(self, name: str) -> dict:
        """Add a category at the end. Needs ``edit_channels``; ``CategoryNameAlreadyExists`` if the name is taken."""
        response = requests.post(self.CATEGORIES_API_ROUTE.api_route, json={"auth_token": self.user.auth_token, "name": name})
        self._check(response, what="category")
        return response.json().get("category", {})

    def rename_category(self, category_id: str, name: str) -> dict:
        """Rename a category. Needs ``edit_channels``."""
        response = requests.put(self.CATEGORY_API_ROUTE.api_route.format(category_id=category_id), json={"auth_token": self.user.auth_token, "name": name})
        self._check(response, what="category")
        return response.json().get("category", {})

    def delete_category(self, category_id: str) -> None:
        """Delete a category; its channels stay, uncategorised. Needs ``edit_channels``."""
        response = requests.delete(self.CATEGORY_API_ROUTE.api_route.format(category_id=category_id), params={"auth_token": self.user.auth_token})
        self._check(response, what="category")

    def reorder_categories(self, category_ids: list[str]) -> list[dict]:
        """Put these categories first, in this order. Needs ``edit_channels``."""
        response = requests.put(self.CATEGORY_ORDER_API_ROUTE.api_route, json={"auth_token": self.user.auth_token, "category_ids": list(category_ids)})
        self._check(response, what="category")
        return response.json().get("categories", [])

    def list_pins(self, channel_id: str) -> list[dict]:
        """A channel's pinned messages, newest pin first (each message also has ``pinned_by`` and ``pinned_at``)."""
        response = requests.get(self.PINS_API_ROUTE.api_route.format(channel_id=channel_id), params={"auth_token": self.user.auth_token})
        self._check(response)
        return response.json().get("pins", [])

    def pin_message(self, channel_id: str, message_id: str) -> bool:
        """Pin a message (needs ``moderate_content``). True if it was newly pinned, False if it already was."""
        response = requests.put(self.PIN_API_ROUTE.api_route.format(channel_id=channel_id, message_id=message_id), params={"auth_token": self.user.auth_token})
        self._check(response, what="pin" if response.status_code == 409 else "message")
        return not response.json().get("already", False)

    def unpin_message(self, channel_id: str, message_id: str) -> bool:
        """Unpin a message (needs ``moderate_content``). True if it was pinned, False if it was not."""
        response = requests.delete(self.PIN_API_ROUTE.api_route.format(channel_id=channel_id, message_id=message_id), params={"auth_token": self.user.auth_token})
        self._check(response)
        return bool(response.json().get("removed", False))

    def delete_channel(self, channel_id: str) -> None:
        """
        Delete a channel.
        
        Args:
            channel_id (str): The channel's id.
            
        Returns:
            None.
        
        Example:
            .. code-block:: python

                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> client.channels.delete_channel("channel_id")
        """
        params = {
            "auth_token": self.user.auth_token
        }
        
        if not self.user.is_admin and not self.user.is_server_owner:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
    
        response = requests.delete(
            self.DELETE_CHANNEL_API_ROUTE.api_route.format(channel_id=channel_id),
            params=params
        )
        
        if response.status_code == 403:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
        elif response.status_code == 404:
            raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")
        elif response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
    def add_user(self, channel_id: str, user_id: str) -> None:
        """
        Add a user to a channel.
        
        Args:
            channel_id (str): The channel's id.
            user_id (str): The user's id.
        
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> user_id = "9ad0dc2f-536v-43f5-x6g4-2dfbh564234"
                >>> client.channels.add_user(channel_id, user_id)
        """
        payload = {
            "to_add_user_id": user_id,
            "auth_token": self.user.auth_token
        }
        
        if not self.user.is_admin and not self.user.is_server_owner:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
        
        response = requests.put(
            self.ADD_USER_TO_CHANNEL_API_ROUTE.api_route.format(channel_id=channel_id),
            params=None,
            json=payload
        )
        
        if response.status_code == 403:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
        elif response.status_code == 404:
            if user_id in _detail(response):
                raise UserNotFound(f"The provided user id '{user_id}' does not exist.")
            elif channel_id in _detail(response):
                raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")
        elif response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
        
    def remove_user(self, channel_id: str, user_id: str) -> None:
        """
        Remove a user from a channel.
        
        Args:
            channel_id (str): The channel's id.
            user_id (str): The user's id.
            
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> user_id = "9ad0dc2f-536v-43f5-x6g4-2dfbh564234"
                >>> client.channels.remove_user(channel_id, user_id)
        
        """
        params = {
            "to_remove_user_id": user_id,
            "auth_token": self.user.auth_token
        }
        
        if not self.user.is_admin and not self.user.is_server_owner:
            raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
        
        response = requests.delete(
            self.REMOVE_USER_FROM_CHANNEL_API_ROUTE.api_route.format(channel_id=channel_id),
            params=params
        )
        
        if response.status_code == 403:
            detail = str(response.json().get("detail") or "")
            if "server owner" in detail or "user is admin" in detail:
                raise FaildToRemoveUserFromChannelUserIsAdmin("Operation not permitted. The user is an admin or a server owner.")
            else:
                raise NotAnAdminOrServerOwner("Operation not permitted. You are not an admin or a server owner.")
        elif response.status_code == 404:
            if user_id in _detail(response):
                raise UserNotFound(f"The provided user id '{user_id}' does not exist.")
            elif channel_id in _detail(response):
                raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")
        elif response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
    
    def load_messages(self, channel_id: str) -> list[MessageModel]:
        """
        Load messages from a channel.
        
        Args:
            channel_id (str): The channel's id.
        
        Returns:
            list[MessageModel]: A list of MessageModel objects.
        
        Example:
            .. code-block:: python
            
                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> messages = client.channels.load_messages(
                ...    channel_id=channel_id
                ... )
        """
        self.logger.debug(
            "Loading messages channel_id=%s instance=%s",
            channel_id,
            self.instance_url,
        )
        params = {
            "auth_token": self.user.auth_token
        }
        
        response = requests.get(
            self.LOAD_MESSAGES_API_ROUTE.api_route.format(channel_id=channel_id),
            params=params
        )
        
        if response.status_code == 404:
            raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")
        elif response.status_code == 400:
            if "messages_per_page" in _detail(response):
                raise ExceededMaxMessagesPerPage("The number of messages per page exceeds the maximum limit.")
            else:
                raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
        messages = response.json().get("messages")
        messages = [MessageModel().parse_json(message) for message in messages]
        self.logger.info(
            "Loaded %s messages channel_id=%s instance=%s",
            len(messages),
            channel_id,
            self.instance_url,
        )

        return messages

    async def load_messages_async(self, channel_id: str) -> list[MessageModel]:
        return await asyncio.to_thread(self.load_messages, channel_id)

    def upload_file(self, file_path: str | None = None, file_data: bytes | None = None, filename: str | None = None, directory: str = "uploads") -> str:
        """
        Upload a file to the CDN and get the URL.

        Args:
            file_path (str): Path to the file to upload (alternative to file_data)
            file_data (bytes): File data as bytes (alternative to file_path)
            filename (str): Filename when using file_data (required if not using file_path)
            directory (str): Target directory for upload ("uploads", "images", etc.)

        Returns:
            str: The CDN URL of the uploaded file.

        Example:
            .. code-block:: python

                >>> file_url = client.channels.upload_file(file_path="image.png")
                >>> file_url = client.channels.upload_file(file_data=binary_data, filename="image.png")
        """
        if file_path and file_data:
            raise ValueError("Provide either file_path or file_data, not both")

        if not file_path and not file_data:
            raise ValueError("Provide either file_path or file_data")

        if not file_path and file_data and not filename:
            raise ValueError("filename is required when providing file_data")

        # Prepare multipart form data
        files = {}
        if file_path:
            try:
                with open(file_path, 'rb') as f:
                    files['file'] = (file_path.split('/')[-1], f.read())
            except FileNotFoundError:
                raise FileNotFoundError(f"File not found: {file_path}")
            except IOError as e:
                raise IOError(f"Error reading file {file_path}: {e}")
        else:
            # file_data and filename provided
            files['file'] = (filename, file_data)

        data = {
            'auth_token': self.user.auth_token,
            'directory': directory
        }

        response = requests.post(
            self.STORAGE_UPLOAD_API_ROUTE.api_route,
            files=files,
            data=data
        )

        if response.status_code == 403:
            raise NotAnAdminOrServerOwner("Server owner access required for CDN uploads.")
        elif response.status_code == 400:
            error_detail = response.json().get("detail", "File upload failed")
            raise ValueError(f"Upload failed: {error_detail}")
        elif response.status_code == 404:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formatted")
        elif response.status_code != 201:
            raise Exception(f"Upload failed with status {response.status_code}: {response.text}")

        result = response.json()
        return result.get("url")

    def send_message(
        self,
        channel_id: str,
        message: str,
        attachments: list[str] | None = None,
        reply_to_message_id: str | None = None,
    ) -> None:
        """
        Send a message in a channel with optional attachments.

        Args:
            channel_id (str): The channel's id.
            message (str): The message to send.
            attachments (list[str], optional): List of file paths to attach to the message.
            reply_to_message_id (str, optional): The message of this channel that this one replies to.

        Returns:
            None.

        Example:
            .. code-block:: python

                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> message = "Hello World"
                >>> client.channels.send_message(
                ...    channel_id=channel_id,
                ...    message=message
                ... )

                # With attachments
                >>> client.channels.send_message(
                ...    channel_id=channel_id,
                ...    message="Check this out!",
                ...    attachments=["image.png", "document.pdf"]
                ... )
        """
        self.logger.info(
            "Sending message channel_id=%s instance=%s attachments=%s",
            channel_id,
            self.instance_url,
            len(attachments or []),
        )
        # Prepare data for the request
        data = {
            "auth_token": self.user.auth_token,
            "message": message,
        }
        if reply_to_message_id:
            data["reply_to_message_id"] = reply_to_message_id

        # Prepare multipart form data if attachments are provided
        # One ("attachments", file) entry per file: the server reads a list under that one field name.
        files: list[tuple[str, tuple]] = []
        try:
            for file_path in attachments or []:
                if not isinstance(file_path, str):
                    raise ValueError(f"All attachments must be file paths (strings), got {type(file_path)}")
                try:
                    files.append(("attachments", (file_path.split('/')[-1], open(file_path, 'rb'))))
                except FileNotFoundError:
                    raise FileNotFoundError(f"Attachment file not found: {file_path}")
                except IOError as e:
                    raise IOError(f"Error reading attachment file {file_path}: {e}")
        except BaseException:
            for _, value in files:
                value[1].close()
            raise

        try:
            response = requests.post(
                self.SEND_MESSAGE_API_ROUTE.api_route.format(channel_id=channel_id),
                data=data,
                files=files
            )

            if response.status_code == 400:
                if "the message is too long" in _detail(response):
                    raise MessageIsTooLong("The message is too long")
                else:
                    raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formatted")
            elif response.status_code == 404:
                raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exist.")

            # Check for successful message send
            if response.status_code != 201:
                try:
                    error_detail = response.json().get("detail", "Unknown error")
                except ValueError:
                    raise Exception(f"Failed to send message: HTTP {response.status_code}") from None
                raise Exception(f"Failed to send message: {error_detail}")
            self.logger.debug(
                "Sent message channel_id=%s instance=%s length=%s",
                channel_id,
                self.instance_url,
                len(message),
            )

        finally:
            # Close file handles
            for _, value in files:
                if hasattr(value[1], 'close'):
                    value[1].close()

    async def send_message_async(
        self,
        channel_id: str,
        message: str,
        attachments: list[str] | None = None,
        reply_to_message_id: str | None = None,
    ) -> None:
        await asyncio.to_thread(self.send_message, channel_id, message, attachments, reply_to_message_id)
        
    def mark_message_as_read(self, channel_id: str, message_id: str) -> None:
        """
        Mark as a message as being red.
        
        Args:
            channel_id (str): The channel's id.
            message_id (str): The message's id.
            
        Returns:
            None.
        
        Example:
            .. code-block:: python

                >>> channel_id = "6da0492c-631e-53f0-8f9f-2cbab5045351"
                >>> message_id = "9ad0dc2f-536v-43f5-x6g4-2dfbh564234"
                >>> client.channels.mark_message_as_read(
                ...    channel_id=channel_id,
                ...    message_id=message_id
                ... )
        """
        self.logger.debug(
            "Marking message as read channel_id=%s message_id=%s",
            channel_id,
            message_id,
        )
        payload = {
            "message_id": message_id,
            "auth_token": self.user.auth_token
        }
        
        response = requests.put(
            self.MARK_MESSAGE_AS_READ_API_ROUTE.api_route.format(channel_id=channel_id),
            json=payload
        )
        
        if response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        elif response.status_code == 404:
            if "message_id" in _detail(response):
                raise MessageNotFound(f"The provided message id '{message_id}' does not exists.")
            else:
                raise ChannelNotFound(f"The provided channel id '{channel_id}' does not exists.")
        self.logger.debug(
            "Marked message as read channel_id=%s message_id=%s",
            channel_id,
            message_id,
        )

    async def mark_message_as_read_async(self, channel_id: str, message_id: str) -> None:
        await asyncio.to_thread(self.mark_message_as_read, channel_id, message_id)


class ChannelsOptions(OptionsModel):
    """
    Channels options
    """  
    def __init__(self, user: UserModel, **kwargs) -> None:
        """Initialize channel options with the authenticated user context."""
        super().__init__(**kwargs)
        self.user = user
