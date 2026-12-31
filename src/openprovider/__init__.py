"""Python library for the Openprovider REST API.

Reading functions take a Client. Functions that modify something return a Change,
which does nothing until you pass it to Client.apply().

The other modules cover common tasks. The api package has every operation of the API.
"""

import logging

from . import additional_data, api, contracts, customers, dns, domains, preflight, search, tlds
from .client import Change, Client
from .config import Config, load_config
from .errors import (
    ApiError,
    AuthenticationError,
    ConfigError,
    DnssecError,
    InvalidInputError,
    MissingCredentialsError,
    NoAnswerError,
    NotFoundError,
    OpenproviderError,
    PremiumNameError,
    TransportError,
    UnexpectedResponseError,
)
from .money import Price

# Without this, Python prints warnings when the application does not set up logging.
logging.getLogger("openprovider").addHandler(logging.NullHandler())

__all__ = [
    "ApiError",
    "AuthenticationError",
    "Change",
    "Client",
    "Config",
    "ConfigError",
    "DnssecError",
    "InvalidInputError",
    "MissingCredentialsError",
    "NoAnswerError",
    "NotFoundError",
    "OpenproviderError",
    "PremiumNameError",
    "Price",
    "TransportError",
    "UnexpectedResponseError",
    "additional_data",
    "api",
    "contracts",
    "customers",
    "dns",
    "domains",
    "load_config",
    "preflight",
    "search",
    "tlds",
]
