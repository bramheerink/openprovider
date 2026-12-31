"""Checks on input before it goes to the API.

Only what is wrong for every extension. Rules that differ per registry, such as the
shortest name or the longest period, are left to Openprovider.
"""

import re
from collections.abc import Collection, Sequence
from ipaddress import IPv4Address, IPv6Address
from typing import Final

from .errors import InvalidInputError

MAX_YEARS: Final = 10  # the limit of every registry
MAX_PRIORITY: Final = 2**16 - 1
MAX_TTL: Final = 2**31 - 1
MAX_NAME_LENGTH: Final = 253
LABEL: Final = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
RECORD_LABEL: Final = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")
# Python follows the IDNA standard of 2003. The one of 2008 treats these characters
# differently, so converting them could give someone else's domain.
AMBIGUOUS: Final = frozenset("ßς\u200c\u200d")


def domain_name(text: str, what: str = "domain name") -> str:
    """In lower case, without final dot, and in ASCII: "münchen.de" is "xn--mnchen-3ya.de"."""
    name = _ascii_name(text, what)
    labels = name.split(".")
    if len(labels) < 2 or labels[-1].isdigit() or not all(map(LABEL.fullmatch, labels)):
        raise InvalidInputError(f"not a {what}: {text!r}")
    return name


def record_name(text: str, what: str = "record name") -> str:
    """Like a domain name, but one label will do, and _ and a leading * are fine."""
    name = _ascii_name(text, what)
    labels = name.removeprefix("*.").split(".")
    if name != "*" and not all(map(RECORD_LABEL.fullmatch, labels)):
        raise InvalidInputError(f"not a {what}: {text!r}")
    return name


def _ascii_name(text: str, what: str) -> str:
    name = text.strip().lower().removesuffix(".")
    if AMBIGUOUS & set(name):
        raise InvalidInputError(f"write {text!r} in its xn-- form")
    if not name.isascii():
        try:
            name = name.encode("idna").decode("ascii")
        except UnicodeError:
            raise InvalidInputError(f"not a {what}: {text!r}") from None
    if not name or len(name) > MAX_NAME_LENGTH:
        raise InvalidInputError(f"not a {what}: {text!r}")
    return name


def nameservers(names: Sequence[str]) -> list[str]:
    result = [domain_name(name, "nameserver") for name in names]
    if not result:
        raise InvalidInputError("no nameservers given")
    if len(set(result)) < len(result):
        raise InvalidInputError(f"the same nameserver twice: {', '.join(result)}")
    return result


def handle(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise InvalidInputError(f"not a contact handle, as in XX123456-NL: {text!r}")
    return text


def years(value: int) -> int:
    return whole_number(value, "years", 1, MAX_YEARS)


def whole_number(value: int, what: str, lowest: int, highest: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lowest <= value <= highest:
        raise InvalidInputError(f"{what} must be from {lowest} to {highest}, not {value!r}")
    return value


def one_of(value: str, allowed: Collection[str], what: str) -> str:
    if value not in allowed:
        raise InvalidInputError(f"{what} must be one of {', '.join(allowed)}, not {value!r}")
    return value


def text(value: str, what: str) -> str:
    if not value.strip():
        raise InvalidInputError(f"{what} is empty")
    return value


def email(value: str) -> str:
    user, _, host = value.rpartition("@")
    if not re.fullmatch(r"[^@\s]+", user):
        raise InvalidInputError(f"not an email address: {value!r}")
    domain_name(host, "email address")
    return value


def country(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z]{2}", value):
        raise InvalidInputError(f"write the country as two letters, as in NL, not {value!r}")
    return value.upper()


def ip_address(value: str, kind: type[IPv4Address] | type[IPv6Address], what: str) -> str:
    try:
        return str(kind(value))
    except ValueError:
        raise InvalidInputError(f"not an {what} address: {value!r}") from None
