"""Domains in the account, and availability of domains that are not."""

from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import batched
from typing import Final

from ._json import JsonObject, get_int, get_object, get_objects, get_str
from .client import MAX_PARALLEL_REQUESTS, Change, Client
from .errors import NotFoundError, UnexpectedResponseError
from .money import Price, parse_price

# The API checks a batch one by one, so small parallel batches are fastest. 15 per
# request works, 20 gives code 701.
CHECK_BATCH_SIZE: Final = 3
STATUS_FREE: Final = "free"


@dataclass(frozen=True)
class DomainName:
    name: str
    extension: str

    def __str__(self) -> str:
        return f"{self.name}.{self.extension}"

    def as_json(self) -> JsonObject:
        return {"name": self.name, "extension": self.extension}


def parse_domain(text: str) -> DomainName:
    """Split at the first dot: "example.co.uk" is "example" + "co.uk"."""
    name, _, extension = text.strip().rstrip(".").lower().partition(".")
    if not name or not extension:
        raise ValueError(f"not a domain name: {text}")
    return DomainName(name, extension)


@dataclass(frozen=True)
class Domain:
    """A domain in the account. The full API response is in raw."""

    id: int
    name: DomainName
    status: str
    expires: str
    autorenew: str
    nameservers: tuple[str, ...]
    ns_group: str
    raw: JsonObject = field(repr=False, compare=False)


@dataclass(frozen=True)
class Availability:
    name: DomainName
    status: str
    reason: str
    price: Price | None
    """Registration price for the shortest period sold, excluding VAT."""
    is_premium: bool

    @property
    def is_free(self) -> bool:
        return self.status == STATUS_FREE


def _parse(raw: JsonObject) -> Domain:
    name = get_object(raw, "domain")
    return Domain(
        id=get_int(raw, "id"),
        name=DomainName(get_str(name, "name"), get_str(name, "extension")),
        status=get_str(raw, "status"),
        expires=get_str(raw, "expiration_date")[:10],
        autorenew=get_str(raw, "autorenew"),
        nameservers=tuple(get_str(n, "name") for n in get_objects(raw, "name_servers")),
        ns_group=get_str(raw, "ns_group"),
        raw=raw,
    )


def list_domains(client: Client, pattern: str | None = None) -> list[Domain]:
    """All domains, or those whose name matches pattern (* is a wildcard)."""
    params: JsonObject = {"order_by.domain_name": "asc"}
    if pattern:
        params["domain_name_pattern"] = pattern if "*" in pattern else f"*{pattern}*"
    return [_parse(r) for r in client.list_all("domains", params)]


def get_domain(client: Client, domain: str) -> Domain:
    want = parse_domain(domain)
    params = {"domain_name_pattern": want.name, "extension": want.extension}
    for raw in client.list_all("domains", params):
        found = _parse(raw)
        if found.name == want:
            return found
    raise NotFoundError(f"domain not found in this account: {domain}")


def get_details(client: Client, domain: str) -> JsonObject:
    params = {"with_additional_data": True, "with_registry_statuses": True}
    return client.get(f"domains/{get_domain(client, domain).id}", params)


def get_authcode(client: Client, domain: str) -> JsonObject:
    return client.get(f"domains/{get_domain(client, domain).id}/authcode")


def check(client: Client, domains: Iterable[DomainName]) -> list[Availability]:
    """Availability and price, in the order given. Large lists are split up."""
    wanted = list(domains)

    def check_batch(batch: Sequence[DomainName]) -> list[Availability]:
        body = {"domains": [d.as_json() for d in batch], "with_price": True}
        data = client.request("POST", "domains/check", body=body)
        return [_parse_availability(r) for r in get_objects(data, "results")]

    with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
        batches = pool.map(check_batch, batched(wanted, CHECK_BATCH_SIZE))
        found = {a.name: a for batch in batches for a in batch}
    return [found[d] for d in dict.fromkeys(wanted) if d in found]


@dataclass(frozen=True)
class Quote:
    """Live prices for one domain and one year, excluding VAT."""

    register: Price
    renew: Price
    is_premium: bool


def get_quote(client: Client, domain: str) -> Quote:
    """What this exact name costs, now and on renewal. Also right for premium names."""
    name = parse_domain(domain)

    def price(operation: str) -> tuple[Price, bool]:
        params = {
            "domain.name": name.name,
            "domain.extension": name.extension,
            "operation": operation,
            "period": 1,
        }
        data = client.get("domains/prices", params)
        found = parse_price(get_object(data, "price"))
        if found is None:
            raise UnexpectedResponseError(f"no {operation} price for {name}")
        return found, data.get("is_premium") is True

    register_price, register_premium = price("create")
    renew_price, renew_premium = price("renew")
    return Quote(register_price, renew_price, register_premium or renew_premium)


def _parse_availability(raw: JsonObject) -> Availability:
    return Availability(
        name=parse_domain(get_str(raw, "domain")),
        status=get_str(raw, "status"),
        reason=get_str(raw, "reason"),
        price=parse_price(get_object(raw, "price")),
        is_premium=raw.get("is_premium") is True,
    )


def _nameservers(names: Sequence[str]) -> list[JsonObject]:
    return [{"name": n, "seq_nr": i} for i, n in enumerate(names)]


def update(domain: Domain, fields: JsonObject) -> Change:
    return Change("PUT", f"domains/{domain.id}", fields)


def set_nameservers(domain: Domain, nameservers: Sequence[str]) -> Change:
    return update(domain, {"name_servers": _nameservers(nameservers)})


def set_autorenew(domain: Domain, value: str) -> Change:
    """value is "on", "off" or "default"."""
    return update(domain, {"autorenew": value})


def set_lock(domain: Domain, locked: bool) -> Change:
    return update(domain, {"is_locked": locked})


def renew(domain: Domain, years: int = 1) -> Change:
    return Change("POST", f"domains/{domain.id}/renew", {"period": years})


def reset_authcode(domain: Domain) -> Change:
    return Change("POST", f"domains/{domain.id}/authcode/reset", {})


def register(
    domain: str,
    owner: str,
    *,
    admin: str | None = None,
    tech: str | None = None,
    billing: str | None = None,
    years: int = 1,
    autorenew: str = "default",
    nameservers: Sequence[str] = (),
    ns_group: str | None = None,
    additional_data: Mapping[str, str] | None = None,
) -> Change:
    """Register a domain. Contacts are handles; those left out are the owner.

    The requirements module tells which additional_data an extension needs.
    """
    body: JsonObject = {
        "domain": parse_domain(domain).as_json(),
        "period": years,
        "owner_handle": owner,
        "admin_handle": admin or owner,
        "tech_handle": tech or owner,
        "billing_handle": billing or owner,
        "autorenew": autorenew,
    }
    if additional_data:
        body["additional_data"] = dict(additional_data)
    if ns_group:
        body["ns_group"] = ns_group
    if nameservers:
        body["name_servers"] = _nameservers(nameservers)
    return Change("POST", "domains", body)
