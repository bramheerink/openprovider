"""Python library for the Openprovider REST API.

Reading functions take a Client. Functions that modify something return a Change,
which does nothing until you pass it to Client.apply().
"""

from . import dns, domains, search, tlds
from .client import Change, Client
from .config import Config, load_config
from .errors import (
    ApiError,
    AuthenticationError,
    ConfigError,
    NotFoundError,
    OpenproviderError,
    TransportError,
    UnexpectedResponseError,
)
from .money import Price

__all__ = [
    "ApiError",
    "AuthenticationError",
    "Change",
    "Client",
    "Config",
    "ConfigError",
    "NotFoundError",
    "OpenproviderError",
    "Price",
    "TransportError",
    "UnexpectedResponseError",
    "dns",
    "domains",
    "load_config",
    "search",
    "tlds",
]
