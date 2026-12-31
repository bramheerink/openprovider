"""Contracts to sign on the website of Openprovider, most of them for an extension."""

from dataclasses import dataclass

from . import api
from ._json import get_objects, get_str
from .client import Client


@dataclass(frozen=True)
class Contract:
    type: str
    """The extension, or a name such as "wpp" for WHOIS privacy protection."""
    title: str
    is_signed: bool
    sign_on_date: str
    """Empty when not signed."""


def list_contracts(client: Client) -> list[Contract]:
    """Every contract, signed or not, from the account settings."""
    return [
        Contract(
            type=get_str(raw, "type"),
            title=get_str(raw, "title"),
            is_signed=raw.get("is_signed") is True,
            sign_on_date=get_str(raw, "sign_on_date"),
        )
        for raw in get_objects(api.resellers.get_settings(client), "signed_contracts")
    ]
