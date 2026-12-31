"""Check whether a change would succeed, without sending it."""

from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from typing import Final

from . import additional_data, api, contracts, dns, domains, tlds
from ._json import get_decimal, get_object, get_objects, get_str
from .client import MAX_PARALLEL_REQUESTS, Change, Client
from .errors import ApiError, NotFoundError, UnexpectedResponseError
from .money import Price

OPENPROVIDER: Final = "openprovider"  # in the names of its nameservers


@dataclass(frozen=True)
class Check:
    subject: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class Cost:
    """What an operation takes from the account balance."""

    price: Price
    vat_percentage: Decimal
    """As set for the account; 0 when VAT does not apply or is reverse-charged."""
    balance: Decimal | None
    """None when the API does not tell."""
    is_premium: bool

    @property
    def total(self) -> Price:
        return self.price.with_vat(self.vat_percentage)

    @property
    def is_affordable(self) -> bool:
        return self.balance is None or self.total.amount <= self.balance

    def __str__(self) -> str:
        premium = " (premium name)" if self.is_premium else ""
        vat = f" excluding VAT, {self.total} including {self.vat_percentage}%"
        text = f"{self.price}{premium}{vat if self.vat_percentage else ''}; "
        if self.balance is None:
            return text + "balance unknown"
        after = self.balance - self.total.amount
        return text + f"balance {self.balance:.2f}, {after:.2f} afterwards"


def get_cost(client: Client, domain: str, operation: str, years: int = 1) -> Cost:
    """operation is "create", "renew", "transfer", "trade" or "restore"."""
    price, is_premium = domains.get_price(client, domain, operation, years)
    account = api.resellers.get_reseller(client)
    return Cost(
        price=price,
        vat_percentage=get_decimal(account, "vatperc") or Decimal(0),
        balance=get_decimal(account, "balance"),
        is_premium=is_premium,
    )


def registration(
    client: Client,
    domain: str,
    settings: domains.Settings,
    *,
    years: int = 1,
    max_renew: Decimal | None = None,
) -> list[Check]:
    """Is the domain free, affordable and complete, and are contacts and contract in order?"""

    def available() -> Check:
        found = _status(client, domain)
        return Check("availability", found.is_free, found.reason or found.status)

    return _run(
        client,
        available,
        lambda: _period(client, domain, years),
        lambda: _renewal(client, domain, max_renew),
        lambda: _cost(client, domain, "create", years),
        lambda: _premium(client, domain, "create", settings.accept_premium_fee),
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
        found = _status(client, domain)
        if found.is_free:
            return Check("domain", False, "not registered")
        detail = "registered" if found.is_registered else f"status {found.status!r}"
        return Check("domain", found.is_registered, detail)

    return _run(
        client,
        registered,
        lambda: _elsewhere(client, domain),
        lambda: _renewal(client, domain, max_renew),
        lambda: _cost(client, domain, "transfer"),
        lambda: _premium(client, domain, "transfer", settings.accept_premium_fee),
        *_settings(client, domain, "transfer", settings),
    )


def trade(
    client: Client, domain: str, settings: domains.Settings, auth_code: str | None = None
) -> list[Check]:
    """Can this domain be traded, is that affordable, and are the settings in order?

    The API does not tell which extra data a trade needs, so only their names are checked.
    """
    try:
        found = domains.get_domain(client, domain)
    except NotFoundError:
        return [Check("trade", False, "not in this account")]
    if found.raw.get("trade_allowed") is False:
        detail = f"not for .{found.name.extension}; set owner_handle instead"
        return [Check("trade", False, detail)]
    is_new = settings.owner != get_str(found.raw, "owner_handle")
    needs_code = get_str(found.raw, "trade_auth_code_required") == "yes"
    misspelled = additional_data.problems([], settings.additional_data)
    return [
        Check("trade", True, "possible"),
        Check("new owner", is_new, settings.owner if is_new else "already the owner"),
        Check(
            "auth code",
            bool(auth_code) or not needs_code,
            "given" if auth_code else "needed, pass it" if needs_code else "not needed",
        ),
        Check("extra data", not misspelled, "; ".join(misspelled) or "known fields"),
        *_run(
            client,
            lambda: _cost(client, domain, "trade"),
            lambda: _premium(client, domain, "trade", settings.accept_premium_fee),
            *_group(client, settings),
            *_contacts(client, settings.handles),
        ),
    ]


def renewal(
    client: Client, domain: str, years: int = 1, *, accept_premium_fee: Decimal | None = None
) -> list[Check]:
    return _run(
        client,
        lambda: _cost(client, domain, "renew", years),
        lambda: _premium(client, domain, "renew", accept_premium_fee, years),
    )


def restoration(
    client: Client, domain: str, *, accept_premium_fee: Decimal | None = None
) -> list[Check]:
    return _run(
        client,
        lambda: _cost(client, domain, "restore"),
        lambda: _premium(client, domain, "restore", accept_premium_fee),
    )


def group_nameservers(client: Client, group: str, *, accept_dnssec: bool = False) -> list[Check]:
    """Can this group get other nameservers without breaking a domain?"""
    signed = dns.signed_domains(client, group)
    on = f"on for {', '.join(signed)}" if signed else "off for every domain with this group"
    return [Check("DNSSEC", accept_dnssec or not signed, on)]


def leaves_zone_unused(client: Client, domain: domains.Domain, change: Change) -> bool:
    """Whether a change moves the domain to nameservers elsewhere, while it has a zone here."""
    new = domains.nameservers_in(change)
    is_elsewhere = not any(OPENPROVIDER in n.name.lower().split(".") for n in new)
    return bool(new) and is_elsewhere and _zone_exists(client, str(domain.name))


def new_zone(client: Client, zone: str) -> list[Check]:
    exists = _zone_exists(client, zone)
    return [Check("zone", not exists, "already exists" if exists else "does not exist yet")]


def new_record(client: Client, zone: str, record: dns.Record) -> list[Check]:
    if not _zone_exists(client, zone):
        return [Check("zone", False, "not found in this account")]
    present = dns.list_zone_records(client, zone)
    exists = any(
        (r.type, r.name) == (record.type, record.name) and r.has_value(record.value)
        for r in present
    )
    return [
        Check("zone", True, "found"),
        Check("record", not exists, "already exists" if exists else "does not exist yet"),
        _cname([*present, record], record.name),
    ]


def replaced_records(
    client: Client, zone: str, old: Sequence[dns.Record], new: Sequence[dns.Record]
) -> list[Check]:
    """Do the new records go together with those that stay?"""
    present = dns.list_zone_records(client, zone)
    stay = [r for r in present if not any(r.is_same_as(o) for o in old)]
    return [_cname([*stay, *new], record.name) for record in new[:1]]


def _cname(records: Iterable[dns.Record], name: str) -> Check:
    conflict = dns.cname_conflict([r for r in records if r.name == name])
    return Check(
        "CNAME",
        conflict is None,
        "no conflict" if conflict is None else f"must be the only record at {conflict}",
    )


def _run(client: Client, *checks: Callable[[], Check]) -> list[Check]:
    """All checks at the same time, results in order."""
    client.ensure_login()
    with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
        return list(pool.map(lambda check: check(), checks))


def _status(client: Client, domain: str) -> domains.Availability:
    [found] = domains.check_domain(client, [domains.parse_domain(domain)])
    if found.is_unknown:
        raise UnexpectedResponseError(f"no availability for {domain}: {found.reason}")
    return found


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


def _period(client: Client, domain: str, years: int) -> Check:
    extension = domains.parse_domain(domain).extension
    shortest = max((t.min_years for t in tlds.list_tlds(client, (extension,))), default=1)
    ok = years >= shortest
    return Check("period", ok, f"{years} years" if ok else f"at least {shortest} years")


def _cost(client: Client, domain: str, operation: str, years: int = 1) -> Check:
    cost = get_cost(client, domain, operation, years)
    return Check("cost", cost.is_affordable, str(cost))


def _premium(
    client: Client, domain: str, operation: str, accepted: Decimal | None, years: int = 1
) -> Check:
    price, is_premium = domains.get_price(client, domain, operation, years)
    if not is_premium:
        ok = accepted is None
        return Check("premium", ok, "no" if ok else "not a premium name, so there is no fee")
    ok = accepted == price.amount
    return Check("premium", ok, f"{price} {'accepted' if ok else 'must be accepted explicitly'}")


def _group(client: Client, settings: domains.Settings) -> list[Callable[[], Check]]:
    name = settings.ns_group
    if name is None:
        return []

    def exists() -> Check:
        found = any(g.name == name for g in dns.list_groups(client))
        return Check(f"nameserver group {name}", found, "found" if found else "does not exist")

    return [exists]


def _settings(
    client: Client, domain: str, operation: str, settings: domains.Settings
) -> list[Callable[[], Check]]:
    def complete() -> Check:
        extension = domains.parse_domain(domain).extension
        wanted = additional_data.get_additional_data(client, extension, operation)
        problems = additional_data.problems(wanted, settings.additional_data)
        return Check("extra data", not problems, "; ".join(problems) or "complete")

    def owner_complete() -> Check:
        extension = domains.parse_domain(domain).extension
        wanted = additional_data.get_customer_additional_data(client, extension)
        required = [r.name for r in wanted if r.required]
        if not required:
            return Check("owner's extra data", True, "complete")
        contact = api.customers.get_customer(client, settings.owner, with_additional_data=True)
        data = get_object(contact, "additional_data")
        for extra in get_objects(contact, "extension_additional_data"):
            if get_str(extra, "name").lstrip(".") == extension:
                data |= get_object(extra, "data")
        missing = [name for name in required if not get_str(data, name).strip()]
        detail = f"missing on the contact: {', '.join(missing)}" if missing else "complete"
        return Check("owner's extra data", not missing, detail)

    def contract() -> Check:
        extension = domains.parse_domain(domain).extension
        found = next((c for c in contracts.list_contracts(client) if c.type == extension), None)
        if found is None:
            return Check("contract", True, f"none listed for .{extension}")
        detail = "signed" if found.is_signed else f"sign the one for .{extension} on the website"
        return Check("contract", found.is_signed, detail)

    def private_whois() -> Check:
        extension = domains.parse_domain(domain).extension
        allowed = tlds.get_tld(client, extension).get("is_private_whois_allowed") is True
        return Check("private WHOIS", allowed, "possible" if allowed else f"not for .{extension}")

    checks = [
        complete,
        owner_complete,
        contract,
        *_group(client, settings),
        *_contacts(client, settings.handles),
    ]
    return [*checks, private_whois] if settings.private_whois else checks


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
