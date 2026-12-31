"""Checks on input before it goes to the API.

Only what is wrong for every extension. Rules that differ per registry, such as the
shortest name or the longest period, are left to Openprovider.
"""

import re
from collections.abc import Collection, Sequence
from ipaddress import IPv4Address, IPv6Address
from typing import Final
from urllib.parse import unquote

from .errors import InvalidInputError

MAX_YEARS: Final = 10  # the limit of every registry
MIN_NAMESERVERS: Final = 2
MAX_BYTE: Final = 2**8 - 1
MAX_UINT16: Final = 2**16 - 1
MAX_TIMEOUT_SECONDS: Final = 3600
MAX_TTL: Final = 2**31 - 1
MAX_NAME_LENGTH: Final = 253
LABEL: Final = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
RECORD_LABEL: Final = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")
URL_TEXT: Final = re.compile(r"[!-\"$-\[\]-~]+")  # printable ASCII without # and backslash
CONTROL_CHARACTER: Final = re.compile(r"[\x00-\x1f\x7f]")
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


def host_name(text: str) -> str:
    """What a CNAME, MX or NS record points to: a full name, never an address or wildcard."""
    name = _ascii_name(text, "host name")
    labels = name.split(".")
    if len(labels) < 2 or labels[-1].isdigit() or not all(map(RECORD_LABEL.fullmatch, labels)):
        raise InvalidInputError(f"not a full host name, as in mail.example.com: {text!r}")
    return name


def extension(text: str) -> str:
    """Without a dot in front: ".co.uk" is "co.uk"."""
    name = _ascii_name(text.strip().removeprefix("."), "extension")
    if not all(map(LABEL.fullmatch, name.split("."))):
        raise InvalidInputError(f"not an extension: {text!r}")
    return name


def timeout(seconds: float) -> float:
    if not 0 < seconds <= MAX_TIMEOUT_SECONDS:
        raise InvalidInputError(
            f"a timeout is more than 0 and at most {MAX_TIMEOUT_SECONDS} seconds: {seconds}"
        )
    return seconds


def to_ascii(text: str, what: str = "name") -> str:
    """In lower case, without final dot, and with other letters in their xn-- form."""
    name = text.strip().lower().removesuffix(".")
    if AMBIGUOUS & set(name):
        raise InvalidInputError(f"write {text!r} in its xn-- form")
    if not name.isascii():
        try:
            name = name.encode("idna").decode("ascii")
        except UnicodeError:
            raise InvalidInputError(f"not a {what}: {text!r}") from None
    return name


def _ascii_name(text: str, what: str) -> str:
    name = to_ascii(text, what)
    if not name or len(name) > MAX_NAME_LENGTH:
        raise InvalidInputError(f"not a {what}: {text!r}")
    return name


def nameservers(names: Sequence[str]) -> list[str]:
    result = [domain_name(name, "nameserver") for name in names]
    if len(result) < MIN_NAMESERVERS:
        raise InvalidInputError(f"give at least {MIN_NAMESERVERS} nameservers")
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
    return printable(value, what)


def printable(value: str, what: str) -> str:
    """Text on one line; may be empty."""
    if not value.isprintable():
        raise InvalidInputError(f"{what} has a line break or another control character")
    return value


def email(value: str) -> str:
    user, _, host = value.rpartition("@")
    if not re.fullmatch(r"[^@\s]+", user) or host != host.strip() or not value.isprintable():
        raise InvalidInputError(f"not an email address: {value!r}")
    domain_name(host, "email address")
    return value


def country(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z]{2}", value):
        raise InvalidInputError(f"write the country as two letters, as in NL, not {value!r}")
    return value.upper()


def ip_address(value: str, kind: type[IPv4Address] | type[IPv6Address], what: str) -> str:
    try:
        if "%" in value:  # an address that only means something on one machine
            raise ValueError(value)
        return str(kind(value))
    except ValueError:
        raise InvalidInputError(f"not an {what} address: {value!r}") from None


def api_path(path: str) -> str:
    """Refuse a path that could reach another object than the one meant.

    An empty part comes from an empty name: DELETE customers/ is not about one customer.
    """
    decoded = unquote(path.partition("?")[0])
    parts = decoded.removeprefix("/").split("/")
    if (
        {"", ".", ".."} & set(parts)
        or not URL_TEXT.fullmatch(path)
        or CONTROL_CHARACTER.search(decoded)
    ):
        raise InvalidInputError(f"not an API path: {path!r}")
    return path
