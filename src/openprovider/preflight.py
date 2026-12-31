"""Check whether a change would succeed, without sending it."""

from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

from . import api, dns, domains, requirements
from ._json import JsonObject, get_str
from .client import MAX_PARALLEL_REQUESTS, Client
from .errors import ApiError
from .money import Price


@dataclass(frozen=True)
class Check:
    subject: str
    ok: bool
    detail: str


def registration(
    client: Client,
    domain: str,
    handles: Iterable[str],
    *,
    years: int = 1,
    additional_data: Mapping[str, str] | None = None,
    max_renew: Decimal | None = None,
) -> list[Check]:
    """Is the domain free, affordable and complete, and do the contacts exist?

    Openprovider can still refuse for reasons the API does not tell beforehand, such as
    an unsigned contract.
    """

    def available() -> Check:
        found = domains.check(client, [domains.parse_domain(domain)])
        if not found:
            return Check("availability", False, "no answer for this name")
        return Check("availability", found[0].is_free, found[0].reason or found[0].status)

    def prices() -> list[Check]:
        quote = domains.get_quote(client, domain)
        return [_renewal(quote.renew, max_renew), _balance(client, quote.register, years)]

    return _run(
        available,
        prices,
        lambda: _additional_data(client, domain, "create", additional_data or {}),
        *_contacts(client, handles),
    )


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


def _run(*checks: Callable[[], Check | list[Check]]) -> list[Check]:
    """All checks at the same time, results in order."""
    with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
        results = list(pool.map(lambda check: check(), checks))
    return [c for r in results for c in (r if isinstance(r, list) else [r])]


def _renewal(price: Price, limit: Decimal | None) -> Check:
    if limit is None:
        return Check("renewal", True, f"{price} a year")
    ok = price.amount <= limit
    return Check("renewal", ok, f"{price} a year, {'within' if ok else 'above'} {limit}")


def _balance(client: Client, price: Price, years: int = 1) -> Check:
    balance = Decimal(get_str(api.resellers.get_reseller(client), "balance") or "0")
    cost = Price(price.amount * years, price.currency)
    return Check("balance", balance >= cost.amount, f"{balance:.2f}, costs {cost} excluding VAT")


def _additional_data(client: Client, domain: str, operation: str, data: Mapping[str, str]) -> Check:
    extension = domains.parse_domain(domain).extension
    wanted = requirements.for_domain(client, extension, operation)
    problems = requirements.problems(wanted, data)
    return Check("extra data", not problems, "; ".join(problems) or "complete")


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
