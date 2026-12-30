
from __future__ import annotations

__all__ = [
    "Users",
    "UsersOptions",
    "ONLINE_USER_STATUS",
    "OFFLINE_USER_STATUS",
    "INVISIBLE_USER_STATUS"
]

import asyncio
import requests

from pypufferblow.logging_utils import get_sdk_logger

# Routes
from pypufferblow.routes import users_routes

# Exceptions
from pypufferblow.exceptions import (
    UsernameNotFound,
    InvalidPassword,
    UsernameAlreadyExists,
    BadAuthToken,
    InvalidStatusValue,
    InvalidProfileValue,
    ServerError,
)

# Models
from pypufferblow.models.user_model import UserModel
from pypufferblow.models.route_model import Route
from pypufferblow.models.options_model import OptionsModel

ONLINE_USER_STATUS: str = "ONLINE"
OFFLINE_USER_STATUS: str = "OFFLINE"
INVISIBLE_USER_STATUS: str = "INVISIBLE"

USER_STATUS: list[str] = [
    ONLINE_USER_STATUS,
    OFFLINE_USER_STATUS,
    INVISIBLE_USER_STATUS
]

class Users:
    """
    The underline class for managing the users routes.
    
    Attributes:
        user (UserModel): The user model.
        
        is_signed_in (bool, default: False): The user's sign-in status.
        is_owner (bool, default: False): The user's owner status.
        is_admin (bool, default: False): The user's admin status
        
        API_ROUTES (list[Route]): The list of the API routes.
        SIGNIN_API_ROUTE (Route): The sign-in API route.
        SIGNUP_API_ROUTE (Route): The sign-up API route.
        PROFILE_API_ROUTE (Route): The profile API route.
        RESET_AUTH_TOKEN_API_ROUTE (Route): The reset auth token API route.
        LIST_USERS_API_ROUTE (Route): The list users API route.
        
        
    """
    API_ROUTES: list[Route] = users_routes

    SIGNIN_API_ROUTE: Route = users_routes[0]
    SIGNUP_API_ROUTE: Route = users_routes[1]
    PROFILE_API_ROUTE: Route = users_routes[2]
    RESET_AUTH_TOKEN_API_ROUTE: Route = users_routes[3]
    LIST_USERS_API_ROUTE: Route = users_routes[4]
    UPLOAD_AVATAR_API_ROUTE: Route = users_routes[5]
    UPLOAD_BANNER_API_ROUTE: Route = users_routes[6]
    UPDATE_APPEARANCE_API_ROUTE: Route = users_routes[7]
    
    user: UserModel = None
    
    is_signed_in: bool = False
    is_owner: bool = False
    is_admin: bool = False
    
    def __init__(self, options: UsersOptions) -> None:
        """
        Initialize the Users object with the given options.

        Args:
            options (UsersOptions): The options for the Users object, including
                home instance targeting plus user credentials.
        
        Returns:
            None.
        """
        self.options = options
        
        self.host = options.host
        self.port = options.port
        self.instance = options.instance_url
        self.instance_url = options.instance_url
        self.username = options.username
        self.password = options.password
        self.logger = get_sdk_logger("users")
        
        self.user = UserModel()

    def sign_up(self) -> None:
        """
        Sign up.
        
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> client.users.sign_up()
        """
        self.logger.info(
            "Signing up username=%s on home instance=%s",
            self.username,
            self.instance_url,
        )
        payload = {
            "username": self.username,
            "password": self.password
        }
        
        response = requests.post(
            self.SIGNUP_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code == 409:
            raise UsernameAlreadyExists(f"The provided username '{self.username}' already exists.")

        self._raise_if_failed(response)
        self.user.auth_token = response.json().get("auth_token")
        
        self.is_signed_in = True
        
        self.user = self.get_user_profile()
        self.user.auth_token = response.json().get("auth_token")
        self.is_owner = self.user.is_owner
        self.is_admin = self.user.is_admin
        self.logger.info("Signed up username=%s user_id=%s", self.user.username, self.user.user_id)

    async def sign_up_async(self) -> None:
        await asyncio.to_thread(self.sign_up)
        
    def sign_in(self) -> str:
        """
        Sign in to the user account.
        
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> auth_token = client.users.sign_in()
        """
        if self.is_signed_in is not None and self.user.auth_token is not None:
            self.logger.debug("Reusing existing auth token for username=%s", self.username)
            return self.user.auth_token
        
        self.logger.info(
            "Signing in username=%s on home instance=%s",
            self.username,
            self.instance_url,
        )
        params = {
            "username": self.username,
            "password": self.password
        }
        
        response = requests.get(
            self.SIGNIN_API_ROUTE.api_route,
            params=params
        )
        
        if response.status_code == 404:
            raise UsernameNotFound(f"The provided username '{self.username}' doesn't seem to be associated with an account.")
        elif response.status_code == 401:
            raise InvalidPassword("The provided password is incorrect.")
        
        self._raise_if_failed(response)
        self.user.auth_token = response.json().get("auth_token")
        self.is_signed_in = True
        self.user = self.get_user_profile()
        self.user.auth_token = response.json().get("auth_token")
        self.logger.info("Signed in username=%s user_id=%s", self.user.username, self.user.user_id)
        
        return self.user.auth_token

    async def sign_in_async(self) -> str:
        return await asyncio.to_thread(self.sign_in)
    
    def get_user_profile(self, user_id: str | None = None) -> UserModel:
        """
        Fetch the current user's profile or another user on the home instance.
        
        Args:
            user_id (str, default: None): The user's user_id.
        
        Returns:
            UserModel: A UserModel containing the user's profile.
        
        Example:
            .. code-block:: python
            
                >>> user: UserModel = client.users.get_user_profile()
        """
        self.logger.debug(
            "Fetching user profile target=%s instance=%s",
            user_id or "self",
            self.instance_url,
        )
        payload = {
            "auth_token": self.user.auth_token
        }
        if user_id is not None:
            payload["user_id"] = user_id

        response = requests.post(
            self.PROFILE_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code in (400, 404):
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")
        
        self._raise_if_failed(response)
        response_data = response.json()
        profile_data = response_data.get("user_data", response_data)

        user = UserModel()
        user.parse_json(data=profile_data)
        user.auth_token = self.user.auth_token
        self.logger.debug("Fetched user profile username=%s user_id=%s", user.username, user.user_id)
    
        return user

    async def get_user_profile_async(self, user_id: str | None = None) -> UserModel:
        return await asyncio.to_thread(self.get_user_profile, user_id)
    
    def update_username(self, new_username: str) -> None:
        """
        Update the user's username.
        
        Args:
            new_username (str): The new user's username.
        
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> client.users.update_username(new_username="new_username")
        """
        payload = {
            "new_username": new_username,
            "auth_token": self.user.auth_token
        }
        
        response = requests.put(
            self.PROFILE_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code == 409:
            raise UsernameAlreadyExists(f"The provided username '{self.username}' already exists.") 

        self._raise_if_failed(response)
        self.user.username = new_username

    async def update_username_async(self, new_username: str) -> None:
        await asyncio.to_thread(self.update_username, new_username)
    
    def update_user_status(self, new_status: str) -> None:
        """
        Update the user's status.
        
        Args:
            new_status (str): The new user's status.
        
        Returns:
            None.
            
        Example:
            .. code-block:: python
            
                >>> from pypufferblow.users import (
                ...    ONLINE_USER_STATUS,
                ...    OFFLINE_USER_STATUS,
                ...    INVISIBLE_USER_STATUS
                ... )
                >>> client.users.update_user_status(
                ...    new_status=ONLINE_USER_STATUS
                ... )
        """
        payload = {
            "status": new_status,
            "auth_token": self.user.auth_token
        }
        
        response = requests.put(
            self.PROFILE_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code in (400, 404):
            raise InvalidStatusValue(
                f"The provided status value '{new_status}' is not supported."
                f"The supported status values are: {', '.join(USER_STATUS)}"
            )
        
        self._raise_if_failed(response)
        self.user.status = new_status

    async def update_user_status_async(self, new_status: str) -> None:
        await asyncio.to_thread(self.update_user_status, new_status)
    
    def update_user_password(self, old_password: str, new_password: str) -> None:
        """
        Update the user's password.
        
        Args:
            old_password (str): The old user's password.
            new_password (str): The new user's password.
        
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> client.users.update_user_password(
                ...    old_password="OLD_NOT_SECURE_PASSWORD",
                ...    new_password="NEW_SUPER_SECURE_PASSWORD"
                ... )
        """
        payload = {
            "old_password": old_password,
            "new_password": new_password,
            "auth_token": self.user.auth_token
        }
        
        response = requests.put(
            self.PROFILE_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code == 401:
            raise InvalidPassword("The provided password is incorrect.")
        self._raise_if_failed(response)

    async def update_user_password_async(self, old_password: str, new_password: str) -> None:
        await asyncio.to_thread(self.update_user_password, old_password, new_password)
    
    def delete_account(self) -> None:
        """Delete this account for good. Only the account's own person can (it asks for the password again).

        The name, picture, bio, friends and keys are erased and every session ends; what the account wrote stays in
        the channels, shown as "Deleted user". The server owner has to hand the server over first.

        Raises:
            InvalidPassword: The password is wrong.
            BadAuthToken: The session is not valid.
            ServerError: The owner tried to delete their account (or the server failed).
        """
        # Next to sign-in: <instance>/api/v1/users/delete
        url = self.SIGNIN_API_ROUTE.api_route.rsplit("/signin", 1)[0] + "/delete"
        response = requests.post(url, json={"auth_token": self.user.auth_token, "password": self.password})

        if response.status_code == 401:
            code = str(response.json().get("error_code") or "")
            if code == "auth.invalid_credentials":
                raise InvalidPassword("The password is wrong.")
            raise BadAuthToken("The instance rejected the auth token (it is missing, malformed or expired).")
        if response.status_code == 409:
            raise ServerError("The owner cannot delete their account. Hand the server over first.")
        if response.status_code >= 400:
            raise ServerError(f"The instance answered {response.status_code}.")
        self.is_signed_in = False

    async def delete_account_async(self) -> None:
        await asyncio.to_thread(self.delete_account)

    def reset_user_auth_token(self) -> None:
        """
        Reset the user's auth_token.
        
        Returns:
            None.
        
        Example:
            .. code-block:: python
            
                >>> client.users.reset_user_auth_token()
        """
        payload = {
            "password": self.password,
            "auth_token": self.user.auth_token
        }
        
        response = requests.post(
            self.RESET_AUTH_TOKEN_API_ROUTE.api_route,
            json=payload
        )
        
        if response.status_code == 404:
            raise InvalidPassword("The provided password is incorrect.")
        elif response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formated")

        self._raise_if_failed(response)
        self.user.auth_token = response.json().get("auth_token")
        self.user.auth_token_expire_time = response.json().get("auth_token_expire_time")

    async def reset_user_auth_token_async(self) -> None:
        await asyncio.to_thread(self.reset_user_auth_token)

    def update_user_about(self, new_about: str) -> None:
        """
        Update the user's about/bio field.

        Args:
            new_about (str): The new about text.

        Returns:
            None.

        Example:
            .. code-block:: python

                >>> client.users.update_user_about("Hello, I'm a software developer!")
        """
        payload = {
            "about": new_about,
            "auth_token": self.user.auth_token
        }

        response = requests.put(
            self.PROFILE_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code in (400, 404):
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formatted")

        self._raise_if_failed(response)
        self.user.about = new_about

    async def update_user_about_async(self, new_about: str) -> None:
        await asyncio.to_thread(self.update_user_about, new_about)

    @staticmethod
    def _raise_if_failed(response) -> None:
        """Whatever status the cases above did not name is still a failure: never carry on as if it worked."""
        if response.status_code >= 400:
            raise ServerError(f"The instance answered {response.status_code}.")

    @staticmethod
    def _raise_for_profile_error(response) -> None:
        """Turn the instance's refusal into the exception that says what was wrong."""
        if response.status_code < 400:
            return
        try:
            body = response.json() or {}
        except ValueError:
            body = {}
        if str(body.get("error_code", "")).startswith("validation."):
            details = body.get("details") or {}
            raise InvalidProfileValue(body.get("message") or "The instance refused that value", details.get("field"))
        if response.status_code in (400, 401, 404):
            # Never the token itself: exception text ends up in logs and tracebacks.
            raise BadAuthToken("The instance rejected the auth token (it is missing, malformed or expired)")
        raise ServerError(f"The instance answered {response.status_code}")

    def update_user_profile_text(self, *, pronouns: str | None = None, custom_status: str | None = None) -> None:
        """
        Set the pronouns and/or the custom status line.

        An omitted argument is left alone and an empty string clears it. The instance limits
        pronouns to 40 characters and the status to 60.

        Raises:
            InvalidProfileValue: A value is over its limit.

        Example:
            .. code-block:: python

                >>> client.users.update_user_profile_text(pronouns="she/her", custom_status="grinding to Phantom")
        """
        payload: dict = {"auth_token": self.user.auth_token}
        if pronouns is not None:
            payload["pronouns"] = pronouns
        if custom_status is not None:
            payload["custom_status"] = custom_status
        if len(payload) == 1:
            return

        response = requests.put(self.PROFILE_API_ROUTE.api_route, json=payload)
        self._raise_for_profile_error(response)

        if pronouns is not None:
            self.user.pronouns = pronouns.strip() or None
        if custom_status is not None:
            self.user.custom_status = custom_status.strip() or None

    async def update_user_profile_text_async(self, *, pronouns: str | None = None, custom_status: str | None = None) -> None:
        await asyncio.to_thread(lambda: self.update_user_profile_text(pronouns=pronouns, custom_status=custom_status))

    def update_user_appearance(
        self,
        *,
        avatar_kind: str | None = None,
        banner_kind: str | None = None,
        accent_color: str | None = None,
        shuffle_avatar_seed: bool = False,
        profile_settings: dict | None = None,
    ) -> dict:
        """
        Change how the profile looks: the avatar/banner mode, the accent colour, and the profile settings.

        Only what is given changes. ``profile_settings`` is a partial object (frame, tone, tone2,
        card_theme, banner_pattern, name_font, motion, sections); the update is all-or-nothing.

        Returns:
            dict: The instance's answer, with the resulting ``avatar_url``, ``banner_url`` and
            the complete ``profile_settings``.

        Raises:
            InvalidProfileValue: A value is not an allowed choice; ``field`` names it.

        Example:
            .. code-block:: python

                >>> client.users.update_user_appearance(profile_settings={"frame": "spines", "sections": {"accounts": True}})
        """
        payload: dict = {"auth_token": self.user.auth_token}
        if avatar_kind is not None:
            payload["avatar_kind"] = avatar_kind
        if banner_kind is not None:
            payload["banner_kind"] = banner_kind
        if accent_color is not None:
            payload["accent_color"] = accent_color
        if shuffle_avatar_seed:
            payload["shuffle_avatar_seed"] = True
        if profile_settings is not None:
            payload["profile_settings"] = profile_settings

        response = requests.put(self.UPDATE_APPEARANCE_API_ROUTE.api_route, json=payload)
        self._raise_for_profile_error(response)

        result = response.json() or {}
        for attribute in ("avatar_url", "banner_url", "avatar_kind", "banner_kind", "profile_settings"):
            if result.get(attribute) is not None:
                setattr(self.user, attribute, result[attribute])
        if accent_color is not None:
            self.user.accent_color = accent_color
        return result

    async def update_user_appearance_async(self, **kwargs) -> dict:
        return await asyncio.to_thread(lambda: self.update_user_appearance(**kwargs))

    def upload_user_avatar(self, avatar_file_path: str) -> str:
        """
        Upload user's avatar image.

        Args:
            avatar_file_path (str): Path to the avatar image file.

        Returns:
            str: The URL of the uploaded avatar.

        Example:
            .. code-block:: python

                >>> avatar_url = client.users.upload_user_avatar("/path/to/avatar.jpg")
        """
        with open(avatar_file_path, 'rb') as file:
            files = {'file': (file.name, file, 'image/jpeg')}
            data = {'auth_token': self.user.auth_token}

            response = requests.post(
                self.UPLOAD_AVATAR_API_ROUTE.api_route,
                files=files,
                data=data
            )

        if response.status_code in (400, 404):
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formatted")
        elif response.status_code == 500:
            raise Exception("Avatar upload failed")

        self._raise_if_failed(response)
        avatar_url = response.json().get("avatar_url")
        self.user.avatar_url = avatar_url
        return avatar_url

    def upload_user_banner(self, banner_file_path: str) -> str:
        """
        Upload user's banner image.

        Args:
            banner_file_path (str): Path to the banner image file.

        Returns:
            str: The URL of the uploaded banner.

        Example:
            .. code-block:: python

                >>> banner_url = client.users.upload_user_banner("/path/to/banner.jpg")
        """
        with open(banner_file_path, 'rb') as file:
            files = {'file': (file.name, file, 'image/jpeg')}
            data = {'auth_token': self.user.auth_token}

            response = requests.post(
                self.UPLOAD_BANNER_API_ROUTE.api_route,
                files=files,
                data=data
            )

        if response.status_code in (400, 404):
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formatted")
        elif response.status_code == 500:
            raise Exception("Banner upload failed")

        self._raise_if_failed(response)
        banner_url = response.json().get("banner_url")
        self.user.banner_url = banner_url
        return banner_url

    def list_users(self) -> list[UserModel]:
        """
        List all the users.

        Args:
            None.

        Returns:
            list[UserModel]: A list of UserModel objects.
        """
        self.logger.debug("Listing users on home instance=%s", self.instance_url)
        params = {
            "auth_token": self.user.auth_token
        }

        response = requests.get(
            self.LIST_USERS_API_ROUTE.api_route,
            params=params
        )

        if response.status_code == 400:
            raise BadAuthToken(f"The provided auth-token '{self.user.auth_token}' is not correctly formatted")

        self._raise_if_failed(response)
        users = response.json().get("users")
        users = [UserModel().parse_json(data=user) for user in users]
        self.logger.info("Listed %s users on home instance=%s", len(users), self.instance_url)

        return users

    async def list_users_async(self) -> list[UserModel]:
        return await asyncio.to_thread(self.list_users)
        
class UsersOptions(OptionsModel):
    """
    UsersOptions class used for managing the Users object options.
    """
    pass
