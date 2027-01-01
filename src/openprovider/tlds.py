"""Extensions Openprovider sells, with their prices."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from . import _validate
from ._json import JsonObject, as_object, get_int, get_object, get_str, get_strings
from .client import Client
from .errors import UnexpectedResponseError
from .money import Price, parse_price

TLD_CACHE: Final = "tlds.json"
TLD_MAX_AGE_SECONDS: Final = 3600


@dataclass(frozen=True)
class Tld:
    """An extension. Prices are for min_years, the shortest period sold."""

    name: str
    member_price: Price | None
    """Registration price with an Openprovider membership."""
    list_price: Price | None
    """Registration price without a membership."""
    renew_price: Price | None
    """Renewal price with an Openprovider membership."""
    min_years: int
    restrictions: tuple[str, ...]

    @property
    def yearly_renewal(self) -> Price | None:
        return self.renew_price and self.renew_price.per_year(self.min_years)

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
        restrictions=get_strings(raw, "restrictions"),
    )


def list_tlds(client: Client, names: Sequence[str] = (), *, refresh: bool = False) -> list[Tld]:
    """All active extensions, or only those named.

    Fetching all of them takes the API about 20 seconds, so that list is cached for an
    hour; refresh=True fetches it again. Named extensions are always fetched.
    """
    names = [_validate.extension(name) for name in names]
    params: JsonObject = {"with_price": True, "with_restrictions": True, "status": "ACT"}
    if names:
        return [_parse(r) for r in client.list_all("tlds", {**params, "extensions": names})]
    cached = None if refresh else client.read_cache(TLD_CACHE, TLD_MAX_AGE_SECONDS)
    if isinstance(cached, list):
        return [_parse(as_object(r)) for r in cached]
    rows = client.list_all("tlds", params)
    client.write_cache(TLD_CACHE, rows)
    return [_parse(r) for r in rows]


def is_price_list_cached(client: Client) -> bool:
    """Whether list_tlds() has all extensions at hand, without 20 seconds of fetching."""
    return isinstance(client.read_cache(TLD_CACHE, TLD_MAX_AGE_SECONDS), list)


def cached_names(client: Client) -> list[str]:
    """Names of the extensions in the cached price list, however old. Empty without one."""
    cached = client.read_cache(TLD_CACHE, math.inf)
    return [get_str(as_object(r), "name") for r in cached] if isinstance(cached, list) else []


def get_tld(client: Client, name: str) -> JsonObject:
    params = {"with_price": True, "with_restrictions": True}
    return client.get(f"tlds/{_validate.extension(name)}", params)
