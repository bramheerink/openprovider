"""Openprovider's public price sheet: much faster than the API, but up to a day old.

Only used to choose extensions, never for a price that is shown or paid. Openprovider may
change or remove the sheet, so whoever uses it must be able to do without.
"""

import csv
import http.client
import urllib.request
from collections.abc import Iterable
from decimal import Decimal
from typing import Final
from urllib.parse import urlencode

from .errors import TransportError, UnexpectedResponseError

URL: Final = (
    "https://docs.google.com/spreadsheets/d/1Kb33fSbkeQUfBynC5ofRXGMCxtq9ylAJ4GggW2RPHAk/gviz/tq"
)
DOMAINS_TAB: Final = "1726709886"
# Extension, years, and the price for non-members, for members, and for Supreme members.
QUERY: Final = "select A,B,D,E,F where C='renew'"
TIMEOUT_SECONDS: Final = 10
COLUMNS: Final = 5
MIN_EXTENSIONS: Final = 1000
"""There are 2000; with far fewer, the sheet is no longer what this expects."""


def fetch_lowest_renewals() -> dict[str, Decimal]:
    """The lowest yearly renewal price of every extension, in euros, whatever membership."""
    query = urlencode({"gid": DOMAINS_TAB, "headers": 2, "tqx": "out:csv", "tq": QUERY})
    try:
        with urllib.request.urlopen(f"{URL}?{query}", timeout=TIMEOUT_SECONDS) as response:
            text = response.read().decode()
    except (OSError, http.client.HTTPException, UnicodeDecodeError) as e:
        raise TransportError(f"no price sheet: {e}") from e
    return parse_lowest_renewals(text.splitlines())


def parse_lowest_renewals(lines: Iterable[str]) -> dict[str, Decimal]:
    lowest: dict[str, Decimal] = {}
    try:
        for row in list(csv.reader(lines))[1:]:
            tld, years, *prices = row
            if len(row) != COLUMNS:
                raise ValueError(f"{len(row)} columns")
            amounts = [Decimal(p.replace("€", "").replace(",", "")) for p in prices if p]
            if tld and amounts:
                yearly = min(amounts) / int(years)
                lowest[tld] = min(yearly, lowest.get(tld, yearly))
    except (ValueError, ArithmeticError, csv.Error) as e:
        raise UnexpectedResponseError(f"price sheet: {e!r}") from e
    if len(lowest) < MIN_EXTENSIONS:
        raise UnexpectedResponseError(f"price sheet: only {len(lowest)} extensions")
    return lowest
