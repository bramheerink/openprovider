"""Find free domains that are short and stay cheap after the first year."""

import logging
import string
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import product
from typing import Final

from . import _validate
from .client import TIMEOUT_SECONDS, Client
from .domains import DomainName, check_domain, parse_domain
from .errors import InvalidInputError
from .money import Price
from .tlds import Tld, list_tlds

MAX_CHECKS: Final = 1000

log = logging.getLogger("openprovider")
WILDCARDS: Final = {
    "?": string.ascii_lowercase,
    "#": string.digits,
    "*": string.ascii_lowercase + string.digits,
}


class TooManyChecksError(InvalidInputError):
    """The search would check more domains than allowed."""


@dataclass(frozen=True)
class Criteria:
    """Which extensions qualify. Prices are yearly, excluding VAT."""

    tlds: tuple[str, ...] = ()
    """Only these extensions; empty means all."""
    max_tld_length: int | None = None
    max_renew: Decimal | None = None
    max_first_year: Decimal | None = None
    include_premium: bool = False


@dataclass(frozen=True)
class Offer:
    """A free domain. Prices are yearly; the first payment covers tld.min_years."""

    name: DomainName
    first_year: Price
    renew: Price | None
    """None when unknown, as for premium names: their renewal price can differ."""
    tld: Tld
    is_premium: bool


def expand(pattern: str, max_names: int = MAX_CHECKS) -> list[str]:
    """Names matching pattern: ? is a letter, # a digit, * either."""
    example = "".join("0" if c in WILDCARDS else c for c in pattern)
    if "." in _validate.domain_name(f"{example}.com", "name to search").removesuffix(".com"):
        raise InvalidInputError(f"leave out the extension: {pattern!r}")
    choices = [WILDCARDS.get(c, c) for c in pattern.lower()]
    count = 1
    for c in choices:
        count *= len(c)
    if count > max_names:
        raise TooManyChecksError(f"{pattern!r} matches {count} names, at most {max_names} allowed")
    return ["".join(p) for p in product(*choices)]


def select_tlds(tlds: Iterable[Tld], criteria: Criteria) -> list[Tld]:
    """Extensions that meet the criteria, cheapest renewal first."""

    def fits(tld: Tld) -> bool:
        if criteria.max_tld_length is not None and len(tld.name) > criteria.max_tld_length:
            return False
        return _within(tld.yearly_renewal, criteria.max_renew)

    return sorted(filter(fits, tlds), key=lambda t: (_sort_amount(t.yearly_renewal), t.name))


def search(
    client: Client,
    patterns: Sequence[str],
    criteria: Criteria,
    max_checks: int = MAX_CHECKS,
    *,
    refresh: bool = False,
    timeout: float = TIMEOUT_SECONDS,
) -> list[Offer]:
    """Free domains that meet the criteria, cheapest renewal first.

    Extensions are filtered on price before any availability check. Renewal prices can
    be a day old unless refresh is set; availability and first-year prices are live.
    Names the API gave no answer about within timeout seconds are logged as a warning.
    """
    _validate.timeout(timeout)
    names = list(dict.fromkeys(n for p in patterns for n in expand(p, max_checks)))
    listed = list_tlds(client, criteria.tlds, refresh=refresh)
    unknown = set(criteria.tlds) - {t.name for t in listed}
    if unknown:
        raise InvalidInputError(f"Openprovider does not sell: {', '.join(sorted(unknown))}")
    tlds = {t.name: t for t in select_tlds(listed, criteria)}
    count = len(names) * len(tlds)
    if count > max_checks:
        raise TooManyChecksError(
            f"{len(names)} names x {len(tlds)} extensions = {count} checks, "
            f"at most {max_checks} allowed; narrow the search"
        )
    wanted = (parse_domain(f"{n}.{t}") for t in tlds for n in names)
    checked = check_domain(client, wanted, timeout=timeout)
    unknown_names = [str(a.name) for a in checked if a.is_unknown]
    if unknown_names:
        log.warning("no answer about %d: %s", len(unknown_names), " ".join(unknown_names))
    offers = []
    for a in checked:
        if not a.is_free or a.price is None or (a.is_premium and not criteria.include_premium):
            continue
        tld = tlds[a.name.extension]
        first_year = a.price.per_year(tld.min_years)
        if not _within(first_year, criteria.max_first_year):
            continue
        renew = None if a.is_premium else tld.yearly_renewal
        offers.append(Offer(a.name, first_year, renew, tld, a.is_premium))
    return sorted(offers, key=lambda o: (_sort_amount(o.renew), o.first_year.amount, str(o.name)))


def _within(price: Price | None, limit: Decimal | None) -> bool:
    """An unknown price never satisfies a limit."""
    return limit is None or (price is not None and price.amount <= limit)


def _sort_amount(price: Price | None) -> Decimal:
    return Decimal("Infinity") if price is None else price.amount
