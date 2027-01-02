__all__ = [
    "UsernameNotFound",
    "InvalidPassword",
    "UsernameAlreadyExists",
    "BadAuthToken",
    "InvalidStatusValue",
    "InvalidProfileValue",
    "CategoryNotFound",
    "CategoryNameAlreadyExists",
    "PinLimitReached",
    "CallBusy",
    "CallRefused",
    "PeerNotFound",
    "PeerAlreadyExists",
    "InvalidPeerValue",
    "FaildToInitChannels",
    "NotAnAdminOrServerOwner",
    "ChannelNameAlreadyExists",
    "ChannelNotFound",
    "FaildToRemoveUserFromChannelUserIsAdmin",
    "ExceededMaxMessagesPerPage",
    "MessageIsTooLong",
    "MessageNotFound",
    "UserNotFound",
    "FileNotFound",
    "UnsupportedFileType",
    "IPSecurityError",
    "ServerError"
]


class UsernameNotFound(Exception):
    """Raised when a username lookup fails."""


class InvalidPassword(Exception):
    """Raised when an invalid password is provided."""


class UsernameAlreadyExists(Exception):
    """Raised when attempting to create an existing username."""


class BadAuthToken(Exception):
    """Raised when an auth token is invalid or malformed."""


class InvalidStatusValue(Exception):
    """Raised when an unsupported user status value is used."""


class InvalidProfileValue(Exception):
    """Raised when the instance refuses a profile value (too long, or not an allowed choice).

    ``field`` names the offending field, e.g. ``"about"`` or ``"sections.play"``.
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


class CategoryNotFound(Exception):
    """Raised when a channel category could not be found."""


class CategoryNameAlreadyExists(Exception):
    """Raised when a channel category name is already taken."""


class PinLimitReached(Exception):
    """Raised when a channel already has the most pins it can hold."""


class CallRefused(Exception):
    """Raised when the instance refuses a call action. ``status_code`` is what it answered."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CallBusy(CallRefused):
    """Raised when a call cannot be started because of the caller's own state (already calling, or rang too soon)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, 409)


class PeerNotFound(Exception):
    """Raised when an instance is not one of this instance's federation peers."""


class PeerAlreadyExists(Exception):
    """Raised when adding a federation peer that is already known."""


class InvalidPeerValue(ValueError):
    """Raised when a host, status, mode or policy switch is not valid. ``field`` names the offender."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


class FaildToInitChannels(Exception):
    """Raised when the channels client cannot be initialized."""


class NotAnAdminOrServerOwner(Exception):
    """Raised when privileged actions are attempted without permissions."""


class ChannelNameAlreadyExists(Exception):
    """Raised when creating a channel with a duplicate name."""


class ChannelNotFound(Exception):
    """Raised when a channel could not be found."""


class FaildToRemoveUserFromChannelUserIsAdmin(Exception):
    """Raised when removal of an admin user from a channel is denied."""


class ExceededMaxMessagesPerPage(Exception):
    """Raised when requested messages exceed the allowed page size."""


class MessageIsTooLong(Exception):
    """Raised when a message exceeds server limits."""


class MessageNotFound(Exception):
    """Raised when a message could not be found."""


class UserNotFound(Exception):
    """Raised when a user could not be found."""


class FileNotFound(Exception):
    """Raised when a requested file could not be found."""


class UnsupportedFileType(Exception):
    """Raised when an unsupported file type is provided."""


class IPSecurityError(Exception):
    """Raised for IP security management failures."""


class ServerError(Exception):
    """Raised when server-side operations fail."""

class InviteInvalid(Exception):
    """Raised when an invitation code is wrong, expired, revoked or used up (the server says the same for all of them)."""


class InviteRequired(Exception):
    """Raised when the server being joined needs an invitation code and none was given."""


class JoinPending(Exception):
    """Raised when an action needs a membership that is still waiting for a moderator to approve it."""


class JoinDenied(Exception):
    """Raised when a request to join was declined, or the person is no longer a member."""


class JoinRefused(Exception):
    """Raised when the server being joined refused the join (its federation policy, or a home it could not trust)."""



class EncryptionUnavailable(Exception):
    """Raised when a direct message can't be end-to-end encrypted the way it should be. Nothing was sent."""


class DeviceNotListed(EncryptionUnavailable):
    """Raised when this device isn't on the account's list: it was removed, or the account has ten devices already."""
