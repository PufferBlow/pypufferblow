from __future__ import annotations

__all__ = [
    "System",
    "SystemOptions"
]

import asyncio
import requests
try:
    from loguru import logger
except ImportError:  # pragma: no cover - fallback for minimal SDK installs
    import logging

    logger = logging.getLogger(__name__)

# Routes
from pypufferblow.routes import system_routes

# Exceptions
from pypufferblow.exceptions import (
    BadAuthToken,
    NotAnAdminOrServerOwner,
    ServerError
)

# Models
from pypufferblow.models.route_model import Route
from pypufferblow.models.options_model import OptionsModel

class System:
    """
    The System class for home-instance monitoring, information, and administration operations.

    Attributes:
        API_ROUTES (list[Route]): The list of the API routes.
        LATEST_RELEASE_API_ROUTE (Route): The latest release API route.
        SERVER_STATS_API_ROUTE (Route): The instance stats API route.
        SERVER_INFO_API_ROUTE (Route): The instance info API route.
        SERVER_USAGE_API_ROUTE (Route): The instance usage API route.
        SERVER_OVERVIEW_API_ROUTE (Route): The instance overview API route.
        ACTIVITY_METRICS_API_ROUTE (Route): The activity metrics API route.
        RECENT_ACTIVITY_API_ROUTE (Route): The recent activity API route.
        SERVER_LOGS_API_ROUTE (Route): The instance logs API route.
        UPLOAD_AVATAR_API_ROUTE (Route): The upload instance avatar API route.
        UPLOAD_BANNER_API_ROUTE (Route): The upload instance banner API route.
        UPDATE_SERVER_INFO_API_ROUTE (Route): The update instance info API route.
        USER_REGISTRATIONS_CHART_API_ROUTE (Route): The user registrations chart API route.
        MESSAGE_ACTIVITY_CHART_API_ROUTE (Route): The message activity chart API route.
        ONLINE_USERS_CHART_API_ROUTE (Route): The online users chart API route.
        CHANNEL_CREATION_CHART_API_ROUTE (Route): The channel creation chart API route.
        USER_STATUS_CHART_API_ROUTE (Route): The user status chart API route.
    """
    API_ROUTES: list[Route] = system_routes

    LATEST_RELEASE_API_ROUTE: Route = system_routes[0]
    SERVER_STATS_API_ROUTE: Route = system_routes[1]
    SERVER_INFO_API_ROUTE: Route = system_routes[2]
    SERVER_USAGE_API_ROUTE: Route = system_routes[3]
    SERVER_OVERVIEW_API_ROUTE: Route = system_routes[4]
    ACTIVITY_METRICS_API_ROUTE: Route = system_routes[5]
    RECENT_ACTIVITY_API_ROUTE: Route = system_routes[6]
    SERVER_LOGS_API_ROUTE: Route = system_routes[7]
    UPLOAD_AVATAR_API_ROUTE: Route = system_routes[8]
    UPLOAD_BANNER_API_ROUTE: Route = system_routes[9]
    UPDATE_SERVER_INFO_API_ROUTE: Route = system_routes[2]
    USER_REGISTRATIONS_CHART_API_ROUTE: Route = system_routes[10]
    MESSAGE_ACTIVITY_CHART_API_ROUTE: Route = system_routes[11]
    ONLINE_USERS_CHART_API_ROUTE: Route = system_routes[12]
    CHANNEL_CREATION_CHART_API_ROUTE: Route = system_routes[13]
    USER_STATUS_CHART_API_ROUTE: Route = system_routes[14]
    HEALTH_API_ROUTE: Route = system_routes[15]
    UPDATE_SERVER_APPEARANCE_API_ROUTE: Route = system_routes[16]

    def __init__(self, options: SystemOptions) -> None:
        """
        Initialize the System object with the given options.

        Args:
            options (SystemOptions): The options for the System object.
        """
        self.options = options
        self.host = options.host
        self.port = options.port
        self.instance = options.instance_url
        self.instance_url = options.instance_url
        self.auth_token = options.auth_token

    def get_server_info(self) -> dict:
        """
        Get comprehensive instance configuration information.

        Returns:
            dict: Instance information including settings and configuration.

        Example:
            .. code-block:: python

                >>> instance_info = client.system.get_instance_info()
        """
        params = {"auth_token": self.auth_token}

        response = requests.get(
            self.SERVER_INFO_API_ROUTE.api_route,
            params=params
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code != 200:
            raise ServerError("Failed to fetch instance information")

        return response.json().get("server_info", {})

    def get_instance_info(self) -> dict:
        """
        Preferred alias for `get_server_info()` when referring to the home instance.
        """
        return self.get_server_info()

    def update_server_info(self, **kwargs) -> None:
        """
        Update home-instance configuration settings. Server Owner only.

        Args:
            **kwargs: Instance settings to update. The backend currently expects
                `server_name` and `server_description`, but `instance_name` and
                `instance_description` are accepted here as SDK aliases.

        Example:
            .. code-block:: python

                >>> client.system.update_instance_info(
                ...     server_name="My Instance",
                ...     server_description="A great instance"
                ... )
        """
        field_aliases = {
            "instance_name": "server_name",
            "instance_description": "server_description",
        }
        allowed_fields = [
            'server_name', 'server_description', 'welcome_message', 'is_private', 'max_users',
            'max_message_length', 'max_image_size', 'max_video_size',
            'max_sticker_size', 'max_gif_size',
            'allowed_image_types', 'allowed_video_types', 'allowed_file_types',
            'allowed_sticker_types', 'allowed_gif_types',
        ]

        update_data = {}
        for field, value in kwargs.items():
            field = field_aliases.get(field, field)
            if field in allowed_fields:
                update_data[field] = value

        if not update_data:
            raise ValueError(f"No valid fields provided. Allowed: {', '.join(allowed_fields)}")

        payload = {"auth_token": self.auth_token, **update_data}

        response = requests.put(
            self.UPDATE_SERVER_INFO_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can update instance settings.")
        elif response.status_code != 200:
            raise ServerError("Failed to update instance information")

    def update_server_look(self, **look) -> dict:
        """
        Choose how the server looks. Server Owner (or anyone who manages server settings) only.

        Every part is a choice from a short list, and a part left out is not changed. `None` puts a
        part back to the one derived from the server's id, which is what clients draw until chosen.

        Args:
            icon_style: `initials`, `crop`, `bubble` or `school`.
            tone, tone2: `brass`, `coral`, `rose`, `violet`, `sky` or `sage`.
            icon_face: `default`, `happy`, `wink`, `sleepy`, `surprised` or `grumpy`; drawn in place of `icon_style`.
            banner_pattern: `ripple`, `burst`, `halftone`, `crowd`, `duo`, `bubbles`, `school`, `peek`, `fish`,
                `rings` or `plain`.
            banner_fill: `solid` or `gradient` (`tone` running into `tone2` under the pattern).
            banner_height: `compact`, `regular` or `tall`.
            banner_focus: `top`, `center` or `bottom`, the part of an uploaded banner kept in view.
            banner_line: `address`, `members` or `none`, the line under the server's name.
            name_font: `marcellus`, `barlow` or `condensed`.
            theme: `mono`, `tinted` or `duo`, how much of the colour the channel list takes.

        Instances from before these options refuse the ones they do not know.

        Returns:
            dict: The whole look after the change.

        Raises:
            ValueError: Nothing was given, or a name is not a look setting.
            BadAuthToken: Invalid auth token.
            NotAnAdminOrServerOwner: The caller may not change server settings.
            ServerError: The instance refused the value (the message names it).
        """
        allowed = (
            "icon_style",
            "icon_face",
            "tone",
            "tone2",
            "banner_pattern",
            "banner_fill",
            "banner_height",
            "banner_focus",
            "banner_line",
            "name_font",
            "theme",
        )
        unknown = sorted(set(look) - set(allowed))
        if not look or unknown:
            raise ValueError(f"Give any of {', '.join(allowed)}" + (f"; not {', '.join(unknown)}" if unknown else ""))

        response = requests.put(
            self.UPDATE_SERVER_APPEARANCE_API_ROUTE.api_route,
            json={"auth_token": self.auth_token, "look": look},
        )

        if response.status_code == 401:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can change how the server looks.")
        elif response.status_code != 200:
            raise ServerError(response.json().get("message") or "Failed to update the server look")
        return response.json().get("look", {})

    def update_instance_info(self, **kwargs) -> None:
        """
        Preferred alias for `update_server_info()` when referring to the home instance.
        """
        self.update_server_info(**kwargs)

    def get_server_usage(self) -> dict:
        """
        Get real-time instance usage statistics (CPU, RAM, storage).

        Returns:
            dict: Instance usage metrics.

        Example:
            .. code-block:: python

                >>> usage = client.system.get_instance_usage()
        """
        response = requests.post(self.SERVER_USAGE_API_ROUTE.api_route, json={})

        if response.status_code != 200:
            raise ServerError("Failed to fetch instance usage statistics")

        return response.json().get("server_usage", {})

    def get_instance_usage(self) -> dict:
        """
        Preferred alias for `get_server_usage()` when referring to the home instance.
        """
        return self.get_server_usage()

    def get_health(self) -> dict:
        """
        Get the instance's detailed health (admins only): checks and timings, request latency,
        resource use, 90 days of uptime, recent incidents and linked instances.

        Raises:
            ServerError: The instance refused (not an admin) or could not answer.

        Example:
            .. code-block:: python

                >>> health = client.system.get_health()
                >>> health["latency"]["p95"]
        """
        response = requests.get(self.HEALTH_API_ROUTE.api_route, params={"auth_token": self.auth_token})

        if response.status_code != 200:
            raise ServerError(f"Failed to fetch instance health (HTTP {response.status_code})")

        return response.json().get("health", {})

    async def get_health_async(self) -> dict:
        return await asyncio.to_thread(self.get_health)

    def get_server_stats(self) -> dict:
        """
        Get comprehensive instance statistics.

        Returns:
            dict: Instance statistics including users, channels, and messages.

        Example:
            .. code-block:: python

                >>> stats = client.system.get_instance_stats()
        """
        params = {"auth_token": self.auth_token}

        response = requests.get(
            self.SERVER_STATS_API_ROUTE.api_route,
            params=params
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code != 200:
            raise ServerError("Failed to fetch instance statistics")

        return response.json().get("statistics", {})

    def get_instance_stats(self) -> dict:
        """
        Preferred alias for `get_server_stats()` when referring to the home instance.
        """
        return self.get_server_stats()

    def get_server_overview(self) -> dict:
        """
        Get comprehensive home-instance overview data for the control panel.

        Returns:
            dict: Instance overview statistics.

        Example:
            .. code-block:: python

                >>> overview = client.system.get_instance_overview()
        """
        payload = {"auth_token": self.auth_token}

        response = requests.post(
            self.SERVER_OVERVIEW_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only administrators can access server overview.")

        return response.json().get("server_overview", {})

    def get_instance_overview(self) -> dict:
        """
        Preferred alias for `get_server_overview()` when referring to the home instance.
        """
        return self.get_server_overview()

    def get_activity_metrics(self) -> dict:
        """
        Get current activity metrics for the control panel dashboard.

        Returns:
            dict: Activity metrics data.

        Example:
            .. code-block:: python

                >>> metrics = client.system.get_activity_metrics()
        """
        payload = {"auth_token": self.auth_token}

        response = requests.post(
            self.ACTIVITY_METRICS_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only administrators can access activity metrics.")

        return response.json().get("activity_metrics", {})

    def get_recent_activity(self, limit: int = 10) -> list[dict]:
        """
        Get recent activity events from the home instance.

        Args:
            limit (int): Maximum number of activities to return.

        Returns:
            list[dict]: List of recent activities.

        Example:
            .. code-block:: python

                >>> activities = client.system.get_recent_activity(limit=20)
        """
        payload = {
            "auth_token": self.auth_token,
            "limit": limit
        }

        response = requests.post(
            self.RECENT_ACTIVITY_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code != 200:
            raise ServerError("Failed to fetch recent activity")

        return response.json().get("activities", [])

    def get_server_logs(self, lines: int = 50, search: str = None, level: str = None) -> dict:
        """
        Get home-instance logs with filtering options. Server Owner only.

        Args:
            lines (int): Number of log lines to return (max 1000).
            search (str): Search filter for log content.
            level (str): Log level filter (DEBUG, INFO, WARNING, ERROR, CRITICAL).

        Returns:
            dict: Instance logs data.

        Example:
            .. code-block:: python

                >>> logs = client.system.get_instance_logs(lines=100, level="ERROR")
        """
        if not self._has_required_permissions():
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can access instance logs.")

        payload = {
            "auth_token": self.auth_token,
            "lines": min(lines, 1000)
        }

        if search:
            payload["search"] = search
        if level:
            payload["level"] = level

        response = requests.post(
            self.SERVER_LOGS_API_ROUTE.api_route,
            json=payload
        )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can access instance logs.")
        elif response.status_code != 200:
            raise ServerError("Failed to fetch instance logs")

        return response.json()

    def get_instance_logs(self, lines: int = 50, search: str = None, level: str = None) -> dict:
        """
        Preferred alias for `get_server_logs()` when referring to the home instance.
        """
        return self.get_server_logs(lines=lines, search=search, level=level)

    def get_latest_release(self) -> dict:
        """
        Get information about the latest PufferBlow release.

        Returns:
            dict: Latest release information.

        Example:
            .. code-block:: python

                >>> release = client.system.get_latest_release()
        """
        response = requests.get(self.LATEST_RELEASE_API_ROUTE.api_route)

        if response.status_code == 200:
            return response.json().get("release", {})
        else:
            # Return fallback message if release info not available
            return {"message": "Release information not yet available"}

    def upload_server_avatar(self, avatar_file_path: str) -> str:
        """
        Upload the home instance avatar image. Server Owner only.

        Args:
            avatar_file_path (str): Path to the home instance avatar image file.

        Returns:
            str: The URL of the uploaded avatar.

        Example:
            .. code-block:: python

                >>> avatar_url = client.system.upload_instance_avatar("/path/to/avatar.jpg")
        """
        logger.debug(f"System upload_server_avatar called with file_path='{avatar_file_path}'")

        if not self._has_required_permissions():
            logger.warning("System upload_server_avatar failed: insufficient permissions")
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can update the instance avatar.")

        try:
            with open(avatar_file_path, 'rb') as file:
                files = {'avatar': (file.name, file, 'image/jpeg')}
                data = {'auth_token': self.auth_token}

                logger.debug(f"Making POST request to: {self.UPLOAD_AVATAR_API_ROUTE.api_route}")
                response = requests.post(
                    self.UPLOAD_AVATAR_API_ROUTE.api_route,
                    files=files,
                    data=data
                )

                logger.debug(f"Avatar upload response status: {response.status_code}")

        except IOError as e:
            logger.error(f"System upload_server_avatar failed: could not open file '{avatar_file_path}': {str(e)}")
            raise FileNotFoundError(f"Could not open file: {avatar_file_path}") from e

        if response.status_code == 400:
            logger.warning("System upload_server_avatar failed: invalid auth token (400)")
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            logger.warning("System upload_server_avatar failed: forbidden access (403)")
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can update the instance avatar.")
        elif response.status_code != 201:
            logger.error(f"System upload_server_avatar failed: instance error ({response.status_code}) - Response: {response.text}")
            raise ServerError("Avatar upload failed")

        avatar_url = response.json().get("avatar_url")
        logger.info(f"System upload_server_avatar successful: avatar uploaded to {avatar_url}")
        return avatar_url

    def upload_instance_avatar(self, avatar_file_path: str) -> str:
        """
        Preferred alias for `upload_server_avatar()` when referring to the home instance.
        """
        return self.upload_server_avatar(avatar_file_path)

    def upload_server_banner(self, banner_file_path: str) -> str:
        """
        Upload the home instance banner image. Server Owner only.

        Args:
            banner_file_path (str): Path to the home instance banner image file.

        Returns:
            str: The URL of the uploaded banner.

        Example:
            .. code-block:: python

                >>> banner_url = client.system.upload_instance_banner("/path/to/banner.jpg")
        """
        if not self._has_required_permissions():
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can update the instance banner.")

        with open(banner_file_path, 'rb') as file:
            files = {'banner': (file.name, file, 'image/jpeg')}
            data = {'auth_token': self.auth_token}

            response = requests.post(
                self.UPLOAD_BANNER_API_ROUTE.api_route,
                files=files,
                data=data
            )

        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only server owners can update the instance banner.")
        elif response.status_code != 201:
            raise ServerError("Banner upload failed")

        banner_url = response.json().get("banner_url")
        return banner_url

    def upload_instance_banner(self, banner_file_path: str) -> str:
        """
        Preferred alias for `upload_server_banner()` when referring to the home instance.
        """
        return self.upload_server_banner(banner_file_path)

    # Chart methods
    def get_user_registration_chart(self, period: str = None) -> dict:
        """
        Get user registration chart data.

        Args:
            period (str): Time period (daily, weekly, monthly, 24h, 7d).

        Returns:
            dict: Chart data for user registrations.

        Example:
            .. code-block:: python

                >>> chart = client.system.get_user_registration_chart("weekly")
        """
        payload = {"auth_token": self.auth_token}
        if period:
            payload["period"] = period

        response = requests.post(
            self.USER_REGISTRATIONS_CHART_API_ROUTE.api_route,
            json=payload
        )

        self._raise_for_chart_status(response)

        return response.json().get("chart_data", {})

    def get_message_activity_chart(self, period: str = None) -> dict:
        """
        Get message activity chart data.

        Args:
            period (str): Time period.

        Returns:
            dict: Chart data for message activity.
        """
        payload = {"auth_token": self.auth_token}
        if period:
            payload["period"] = period

        response = requests.post(
            self.MESSAGE_ACTIVITY_CHART_API_ROUTE.api_route,
            json=payload
        )

        self._raise_for_chart_status(response)

        return response.json().get("chart_data", {})

    def get_online_users_chart(self, period: str = None) -> dict:
        """
        Get online users chart data.

        Args:
            period (str): Time period.

        Returns:
            dict: Chart data for online users.
        """
        payload = {"auth_token": self.auth_token}
        if period:
            payload["period"] = period

        response = requests.post(
            self.ONLINE_USERS_CHART_API_ROUTE.api_route,
            json=payload
        )

        self._raise_for_chart_status(response)

        return response.json().get("chart_data", {})

    def get_channel_creation_chart(self, period: str = None) -> dict:
        """
        Get channel creation chart data.

        Args:
            period (str): Time period.

        Returns:
            dict: Chart data for channel creation.
        """
        payload = {"auth_token": self.auth_token}
        if period:
            payload["period"] = period

        response = requests.post(
            self.CHANNEL_CREATION_CHART_API_ROUTE.api_route,
            json=payload
        )

        self._raise_for_chart_status(response)

        return response.json().get("chart_data", {})

    def get_user_status_chart(self) -> dict:
        """
        Get user status distribution chart data.

        Returns:
            dict: Chart data for user status distribution.
        """
        payload = {"auth_token": self.auth_token}

        response = requests.post(
            self.USER_STATUS_CHART_API_ROUTE.api_route,
            json=payload
        )

        self._raise_for_chart_status(response)

        return response.json().get("chart_data", {})

    @staticmethod
    def _raise_for_chart_status(response) -> None:
        """Map a chart reply's status to the SDK's exceptions, so a refusal is never returned as empty data."""
        if response.status_code == 400:
            raise BadAuthToken("Invalid auth token")
        elif response.status_code == 403:
            raise NotAnAdminOrServerOwner("Access forbidden. Only administrators can read chart data.")
        elif response.status_code != 200:
            raise ServerError(f"Failed to fetch chart data (HTTP {response.status_code})")

    def _has_required_permissions(self) -> bool:
        """
        Check if the current user has required permissions for admin operations.
        This is a basic check - the server will do the actual validation.
        """
        return True


class SystemOptions(OptionsModel):
    """
    System options for configuring system operations.
    """
    def __init__(self, auth_token: str, **kwargs):
        """Initialize the instance."""
        super().__init__(**kwargs)
        self.auth_token = auth_token
