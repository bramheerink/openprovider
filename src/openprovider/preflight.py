"""Check whether a change would succeed, without sending it."""

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

from . import api, dns, domains, requirements
from ._json import JsonObject, get_str
from .client import MAX_PARALLEL_REQUESTS, Client
from .errors import ApiError, NotFoundError, UnexpectedResponseError
from .money import Price


@dataclass(frozen=True)
class Check:
    subject: str
    ok: bool
    detail: str


def registration(
    client: Client,
    domain: str,
    settings: domains.Settings,
    *,
    years: int = 1,
    max_renew: Decimal | None = None,
) -> list[Check]:
    """Is the domain free, affordable and complete, and do the contacts exist?

    Openprovider can still refuse for reasons the API does not tell beforehand, such as
    an unsigned contract.
    """

    def available() -> Check:
        found = _status(client, domain)
        return Check("availability", found.is_free, found.reason or found.status)

    return _run(
        available,
        lambda: _renewal(client, domain, max_renew),
        lambda: _balance(client, domain, "create", years),
        *_settings(client, domain, "create", settings),
    )


def transfer(
    client: Client,
    domain: str,
    settings: domains.Settings,
    *,
    max_renew: Decimal | None = None,
) -> list[Check]:
    """Is the domain registered elsewhere, affordable and complete? Not the auth code."""

    def registered() -> Check:
        free = _status(client, domain).is_free
        return Check("domain", not free, "not registered" if free else "registered")

    return _run(
        registered,
        lambda: _elsewhere(client, domain),
        lambda: _renewal(client, domain, max_renew),
        lambda: _balance(client, domain, "transfer"),
        *_settings(client, domain, "transfer", settings),
    )


def trade(client: Client, domain: str, settings: domains.Settings) -> list[Check]:
    return _run(
        lambda: _balance(client, domain, "trade"),
        *_contacts(client, settings.handles),
    )


def restoration(client: Client, domain: str) -> list[Check]:
    return [_balance(client, domain, "restore")]


def new_zone(client: Client, zone: str) -> list[Check]:
    exists = _zone_exists(client, zone)
    return [Check("zone", not exists, "already exists" if exists else "does not exist yet")]


def new_record(client: Client, zone: str, record: JsonObject) -> list[Check]:
    if not _zone_exists(client, zone):
        return [Check("zone", False, "not found in this account")]
    record_type, name = get_str(record, "type"), get_str(record, "name")
    same = dns.find_records(client, zone, record_type, name, get_str(record, "value"))
    return [
        Check("zone", True, "found"),
        Check("record", not same, "already exists" if same else "does not exist yet"),
    ]


def _run(*checks: Callable[[], Check]) -> list[Check]:
    """All checks at the same time, results in order."""
    with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
        return list(pool.map(lambda check: check(), checks))


def _status(client: Client, domain: str) -> domains.Availability:
    found = domains.check(client, [domains.parse_domain(domain)])
    if not found:
        raise UnexpectedResponseError(f"no availability for {domain}")
    return found[0]


def _elsewhere(client: Client, domain: str) -> Check:
    try:
        domains.get_domain(client, domain)
    except NotFoundError:
        return Check("account", True, "not in this account yet")
    return Check("account", False, "already in this account")


def _renewal(client: Client, domain: str, limit: Decimal | None) -> Check:
    price, _ = domains.get_price(client, domain, "renew")
    if limit is None:
        return Check("renewal", True, f"{price} a year")
    ok = price.amount <= limit
    return Check("renewal", ok, f"{price} a year, {'within' if ok else 'above'} {limit}")


def _balance(client: Client, domain: str, operation: str, years: int = 1) -> Check:
    price, _ = domains.get_price(client, domain, operation)
    cost = Price(price.amount * years, price.currency)
    balance = Decimal(get_str(api.resellers.get_reseller(client), "balance") or "0")
    return Check("balance", balance >= cost.amount, f"{balance:.2f}, costs {cost} excluding VAT")


def _settings(
    client: Client, domain: str, operation: str, settings: domains.Settings
) -> list[Callable[[], Check]]:
    def additional_data() -> Check:
        extension = domains.parse_domain(domain).extension
        wanted = requirements.for_domain(client, extension, operation)
        problems = requirements.problems(wanted, settings.additional_data)
        return Check("extra data", not problems, "; ".join(problems) or "complete")

    return [additional_data, *_contacts(client, settings.handles)]


def _contacts(client: Client, handles: Iterable[str]) -> list[Callable[[], Check]]:
    def contact(handle: str) -> Check:
        try:
            found = api.customers.get_customer(client, handle)
        except ApiError as e:
            return Check(f"contact {handle}", False, e.message)
        return Check(f"contact {handle}", True, get_str(found, "company_name") or "found")

    return [partial(contact, handle) for handle in dict.fromkeys(handles)]


def _zone_exists(client: Client, zone: str) -> bool:
    name = dns.zone_name(zone)
    found = api.dns.list_zones(client, name_pattern=name)
    return any(get_str(z, "name") == name for z in found)
