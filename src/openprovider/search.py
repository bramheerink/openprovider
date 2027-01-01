"""Find free domains, with what they cost in the first year and after it."""

import logging
import string
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import product
from typing import Final

from . import _validate, sheet
from .client import TIMEOUT_SECONDS, Client
from .config import DEFAULT_API_URL
from .domains import Availability, DomainName, Problem, check_domain, parse_domain
from .errors import InvalidInputError, TransportError, UnexpectedResponseError
from .money import Price
from .tlds import Tld, is_price_list_cached, list_tlds

MAX_CHECKS: Final = 1000
MAX_NAMES_SHOWN: Final = 10
SHEET_MARGIN: Final = Decimal("1.5")
"""The sheet is in euros and can be a day old. This leaves room for a price that went down,
and for an account in pounds; in other currencies the amounts are higher."""
PROBLEM_TEXTS: Final = {
    Problem.CALLS_LIMIT: "not checked, the limit of Openprovider was reached; "
    "ask again in a minute about %d: %s",
    Problem.REGISTRY_BUSY: "not checked, the registry is busy, %d: %s",
    Problem.NO_ANSWER: "no answer about %d: %s",
}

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
    """Which extensions qualify. Prices are yearly, excluding VAT; None means no limit."""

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


@dataclass(frozen=True)
class Progress:
    """How far a search is."""

    checked: int
    total: int
    offer: Offer | None = None
    """The name checked last, if it is free and meets the criteria."""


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
        raise TooManyChecksError(
            f"{pattern!r} matches {count} names, at most {max_names} allowed; narrow the search"
        )
    return ["".join(p) for p in product(*choices)]


def select_tlds(tlds: Iterable[Tld], criteria: Criteria) -> list[Tld]:
    """Extensions that meet the criteria, cheapest renewal first."""

    def fits(tld: Tld) -> bool:
        if criteria.max_tld_length is not None and len(tld.name) > criteria.max_tld_length:
            return False
        return _within(tld.yearly_renewal, criteria.max_renew)

    return sorted(filter(fits, tlds), key=lambda t: (_sort_amount(t.yearly_renewal), t.name))


def _candidates(client: Client, criteria: Criteria) -> list[str] | None:
    """Extensions that may meet the criteria, or None to look at all of them."""
    limit = criteria.max_renew
    if criteria.max_tld_length is None and limit is None:
        return None
    if client.config.api_url != DEFAULT_API_URL:  # the sheet is about the real prices
        return None
    try:
        lowest = sheet.fetch_lowest_renewals()
    except (TransportError, UnexpectedResponseError) as e:
        log.info("%s; fetching all prices from the API", e)
        return None
    return [
        name
        for name, renewal in lowest.items()
        if (criteria.max_tld_length is None or len(name) <= criteria.max_tld_length)
        and (limit is None or renewal <= limit * SHEET_MARGIN)
    ]


def _list_tlds(client: Client, criteria: Criteria, *, refresh: bool) -> list[Tld]:
    """At least the extensions that meet the criteria, with their prices."""
    if criteria.tlds:
        return list_tlds(client, criteria.tlds)
    if refresh or not is_price_list_cached(client):
        names = _candidates(client, criteria)
        if names is not None:
            return list_tlds(client, names) if names else []
    return list_tlds(client, refresh=refresh)


def search(
    client: Client,
    patterns: Sequence[str],
    criteria: Criteria,
    max_checks: int = MAX_CHECKS,
    *,
    refresh: bool = False,
    timeout: float = TIMEOUT_SECONDS,
    on_progress: Callable[[Progress], None] | None = None,
) -> list[Offer]:
    """Free domains that meet the criteria, cheapest renewal first.

    Extensions are filtered on price before any availability check. Openprovider's public
    price sheet tells which can meet the criteria, so that only their prices are fetched.
    Renewal prices can be an hour old, unless refresh is set or criteria.tlds names the
    extensions; availability and first-year prices are live.
    Logged as a warning: names the API gave no answer about within timeout seconds, free
    premium names that are left out, and what a price limit leaves out of criteria.tlds.
    on_progress is called before the first check and after each one, in the calling thread.
    """
    _validate.timeout(timeout)
    names = list(dict.fromkeys(n for p in patterns for n in expand(p, max_checks)))
    chosen = [_validate.extension(t) for t in criteria.tlds]
    listed = _list_tlds(client, criteria, refresh=refresh)
    unknown = set(chosen) - {t.name for t in listed}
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
    offers: list[Offer] = []
    checks = 0

    def add(a: Availability) -> None:
        nonlocal checks
        checks += 1
        offer = _offer(a, tlds[a.name.extension], criteria)
        if offer:
            offers.append(offer)
        if on_progress:
            on_progress(Progress(checks, count, offer))

    if on_progress:
        on_progress(Progress(0, count))
    checked = check_domain(client, wanted, timeout=timeout, on_result=add)
    if chosen:
        too_expensive = [
            f".{t.name} ({t.yearly_renewal or 'price unknown'})"
            for t in listed
            if not _within(t.yearly_renewal, criteria.max_renew)
        ]
        _warn(f"skipped, renewal above {criteria.max_renew} a year, %d: %s", too_expensive)
    for problem, text in PROBLEM_TEXTS.items():
        _warn(text, [str(a.name) for a in checked if a.problem is problem])
    free = [a for a in checked if a.is_free]
    if not criteria.include_premium:
        _warn("free but premium, left out, %d: %s", [str(a.name) for a in free if a.is_premium])
        free = [a for a in free if not a.is_premium]
    _warn("free but without a price, left out, %d: %s", [str(a.name) for a in free if not a.price])
    if chosen:
        found = {o.name for o in offers}
        too_expensive = [
            f"{a.name} ({a.price.per_year(tlds[a.name.extension].min_years)})"
            for a in free
            if a.price and a.name not in found
        ]
        limit = criteria.max_first_year
        _warn(f"free but first year above {limit}, left out, %d: %s", too_expensive)
    return sorted(offers, key=lambda o: (_sort_amount(o.renew), o.first_year.amount, str(o.name)))


def _warn(text: str, items: Sequence[str]) -> None:
    """Log text with the number of items and the first few; nothing when there are none."""
    if items:
        more = f" and {len(items) - MAX_NAMES_SHOWN} more" if len(items) > MAX_NAMES_SHOWN else ""
        log.warning(text, len(items), " ".join(items[:MAX_NAMES_SHOWN]) + more)


def _offer(a: Availability, tld: Tld, criteria: Criteria) -> Offer | None:
    """None when the name is not free or does not meet the criteria."""
    if not a.is_free or a.price is None or (a.is_premium and not criteria.include_premium):
        return None
    first_year = a.price.per_year(tld.min_years)
    if not _within(first_year, criteria.max_first_year):
        return None
    renew = None if a.is_premium else tld.yearly_renewal
    return Offer(a.name, first_year, renew, tld, a.is_premium)


def _within(price: Price | None, limit: Decimal | None) -> bool:
    """An unknown price never satisfies a limit."""
    return limit is None or (price is not None and price.amount <= limit)


def _sort_amount(price: Price | None) -> Decimal:
    return Decimal("Infinity") if price is None else price.amount
