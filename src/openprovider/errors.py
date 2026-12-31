"""Exceptions raised by this library. All derive from OpenproviderError."""


class OpenproviderError(Exception):
    """Base class for every error this library raises."""


class InvalidInputError(OpenproviderError, ValueError):
    """A value given to the library cannot be right. Nothing was sent."""


class PremiumNameError(OpenproviderError):
    """This is a premium name, and its price was not agreed to. Nothing was sent."""


class DnssecError(OpenproviderError):
    """Other nameservers would break a domain that is signed with DNSSEC. Nothing was sent."""


class ConfigError(OpenproviderError):
    """Credentials or settings are missing or wrong."""


class MissingCredentialsError(ConfigError):
    """There is no username, or no way to get the password."""


class TransportError(OpenproviderError):
    """The API could not be reached."""


class NoAnswerError(TransportError):
    """The request was sent, but no usable answer came back. A change may have been made."""


class UnexpectedResponseError(OpenproviderError):
    """The API answered with something that does not match its specification."""


class NotFoundError(OpenproviderError):
    """The requested object does not exist in this account."""


class ApiError(OpenproviderError):
    """The API refused the request."""

    def __init__(self, status: int, code: int, message: str) -> None:
        super().__init__(f"HTTP {status}, code {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


class AuthenticationError(ApiError):
    """The login was refused."""
