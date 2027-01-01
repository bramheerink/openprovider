"""Extensions Openprovider sells, with their prices."""

import logging
import math
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched
from typing import Final

from . import _validate
from ._json import JsonObject, as_object, get_int, get_object, get_str, get_strings
from .client import MAX_PARALLEL_REQUESTS, Client
from .errors import ApiError, AuthenticationError, TransportError, UnexpectedResponseError
from .money import Price, parse_price

TLD_CACHE: Final = "tlds.json"
TLD_MAX_AGE_SECONDS: Final = 3600
RENEW_YEARS: Final = "renew_years"
"""Our own field in a row of the price list: how many years renew_price is for."""
NAME_TO_PRICE: Final = "qzvtest8"
"""The API only gives the price of a name; this one is not premium anywhere."""
MAX_PARALLEL_PRICES: Final = 24
NAMES_PER_REQUEST: Final = 50  # with 900 the address is too long
PRICE_TIMEOUT_SECONDS: Final = 10

log = logging.getLogger("openprovider")


@dataclass(frozen=True)
class Tld:
    """An extension. Registration prices are for min_years, the shortest period sold."""

    name: str
    member_price: Price | None
    """Registration price with an Openprovider membership."""
    list_price: Price | None
    """Registration price without a membership."""
    renew_price: Price | None
    """Renewal price for renew_years, with an Openprovider membership."""
    min_years: int
    renew_years: int
    """Not always min_years: .as is registered for two years, and then renewed per year."""
    restrictions: tuple[str, ...]

    @property
    def yearly_renewal(self) -> Price | None:
        return self.renew_price and self.renew_price.per_year(self.renew_years)

    @property
    def yearly_first(self) -> Price | None:
        """What the first year costs with a membership."""
        return self.member_price and self.member_price.per_year(self.min_years)


def _parse(raw: JsonObject) -> Tld:
    prices = get_object(raw, "prices")
    min_years = get_int(raw, "min_period", 1)
    if min_years < 1:
        raise UnexpectedResponseError(f"min_period: expected at least 1 year, got {min_years}")
    return Tld(
        name=get_str(raw, "name"),
        member_price=parse_price(get_object(prices, "reseller_price")),
        list_price=parse_price(get_object(prices, "create_price")),
        renew_price=parse_price(get_object(prices, "renew_price")),
        min_years=min_years,
        renew_years=get_int(raw, RENEW_YEARS, min_years),
        restrictions=get_strings(raw, "restrictions"),
    )


def _add_renew_years(client: Client, rows: Sequence[JsonObject]) -> list[JsonObject]:
    """Find out how many years the renewal prices are for, as the price list does not tell.

    It is one year or min_period, so this asks the price of one year where those differ.
    A renewal price is left out when that gets no answer: it could be half of the real one.
    """

    def add(row: JsonObject) -> JsonObject:
        prices = get_object(row, "prices")
        listed = parse_price(get_object(prices, "renew_price"))
        years = get_int(row, "min_period", 1)
        if years <= 1 or listed is None:
            return row
        params = {
            "domain.name": NAME_TO_PRICE,
            "domain.extension": get_str(row, "name"),
            "operation": "renew",
            "period": 1,
        }
        try:
            answer = client.request("GET", "domains/prices", params, timeout=PRICE_TIMEOUT_SECONDS)
            one_year = parse_price(get_object(answer, "price"))
        except AuthenticationError:
            raise
        except (ApiError, TransportError, UnexpectedResponseError) as e:
            log.warning("renewal price of .%s is unknown: %s", get_str(row, "name"), e)
            return {**row, "prices": {k: v for k, v in prices.items() if k != "renew_price"}}
        return {**row, RENEW_YEARS: 1 if one_year == listed else years}

    with ThreadPoolExecutor(MAX_PARALLEL_PRICES) as pool:
        return list(pool.map(add, rows))


def list_tlds(client: Client, names: Sequence[str] = (), *, refresh: bool = False) -> list[Tld]:
    """All active extensions, or only those named.

    Fetching all of them takes 20 to 35 seconds, so that list is cached for an
    hour; refresh=True fetches it again. Named extensions are always fetched.
    """
    names = [_validate.extension(name) for name in names]
    params: JsonObject = {"with_price": True, "with_restrictions": True, "status": "ACT"}
    if names:
        client.ensure_login()

        def fetch(group: Sequence[str]) -> list[JsonObject]:
            return client.list_all("tlds", {**params, "extensions": list(group)})

        with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
            groups = pool.map(fetch, batched(dict.fromkeys(names), NAMES_PER_REQUEST))
            rows = [row for group in groups for row in group]
        return [_parse(r) for r in _add_renew_years(client, rows)]
    cached = None if refresh else client.read_cache(TLD_CACHE, TLD_MAX_AGE_SECONDS)
    if isinstance(cached, list):
        return [_parse(as_object(r)) for r in cached]
    rows = _add_renew_years(client, client.list_all("tlds", params))
    client.write_cache(TLD_CACHE, rows)
    return [_parse(r) for r in rows]


def is_price_list_cached(client: Client) -> bool:
    """Whether list_tlds() has all extensions at hand, without half a minute of fetching."""
    return isinstance(client.read_cache(TLD_CACHE, TLD_MAX_AGE_SECONDS), list)


def cached_names(client: Client) -> list[str]:
    """Names of the extensions in the cached price list, however old. Empty without one."""
    cached = client.read_cache(TLD_CACHE, math.inf)
    return [get_str(as_object(r), "name") for r in cached] if isinstance(cached, list) else []


def get_tld(client: Client, name: str) -> JsonObject:
    params = {"with_price": True, "with_restrictions": True}
    return client.get(f"tlds/{_validate.extension(name)}", params)
