"""Domains in the account, and availability of domains that are not."""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from http import HTTPStatus
from ipaddress import IPv4Address, IPv6Address
from itertools import batched
from typing import Final

from . import _validate, api, operations
from ._json import JsonObject, get_int, get_object, get_objects, get_str, given
from .client import TIMEOUT_SECONDS, Change, Client
from .errors import (
    ApiError,
    AuthenticationError,
    DnssecError,
    InvalidInputError,
    NotFoundError,
    OpenproviderError,
    PremiumNameError,
    TransportError,
    UnexpectedResponseError,
)
from .money import Price, parse_price

# Some registries take a minute to answer, so a request only has names of one registry: a
# slow one then only holds up itself.
NAMES_PER_CHECK: Final = 15  # the most the API accepts
CODE_CALLS_LIMIT: Final = 50
MAX_PARALLEL_CHECKS: Final = 24
STATUS_FREE: Final = "free"
STATUS_REGISTERED: Final = "active"
STATUS_UNKNOWN: Final = "unknown"
AUTORENEW: Final = ("on", "off", "default")
PRICED_OPERATIONS: Final = ("create", "renew", "transfer", "trade", "restore")


@dataclass(frozen=True)
class DomainName:
    name: str
    extension: str

    def __str__(self) -> str:
        return f"{self.name}.{self.extension}"

    def as_json(self) -> JsonObject:
        return {"name": self.name, "extension": self.extension}


def to_unicode(name: str) -> str:
    """How people write a name: "xn--caf-dma.nl" is "café.nl". Other names stay as they are.

    Only to show next to the real name: letters of different scripts can look the same.
    """
    try:
        return name.encode("ascii").decode("idna")
    except UnicodeError:
        return name


def parse_domain(text: str) -> DomainName:
    """Split at the first dot: "example.co.uk" is "example" + "co.uk".

    Names with other letters than a-z get their xn-- form, as in the API's answers.
    """
    name, _, extension = _validate.domain_name(text).partition(".")
    return DomainName(name, extension)


@dataclass(frozen=True)
class Nameserver:
    """One that is part of the domain it serves needs an address: a glue record."""

    name: str
    ip: str | None = None
    ip6: str | None = None

    def __str__(self) -> str:
        return " ".join(filter(None, (self.name, self.ip, self.ip6)))


def _read_nameservers(raw: Mapping[str, object]) -> list[Nameserver]:
    return [
        Nameserver(get_str(n, "name"), get_str(n, "ip") or None, get_str(n, "ip6") or None)
        for n in get_objects(raw, "name_servers")
    ]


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
    is_private_whois_enabled: bool
    is_private_whois_allowed: bool
    raw: JsonObject = field(repr=False, compare=False)

    @property
    def is_dnssec_enabled(self) -> bool:
        return self.raw.get("is_dnssec_enabled") is True

    @property
    def nameservers_in_full(self) -> list[Nameserver]:
        """With the addresses of those that have one."""
        return _read_nameservers(self.raw)


class Problem(StrEnum):
    """Why there is no answer about a name."""

    CALLS_LIMIT = "calls_limit"
    """Openprovider refuses more checks for now, for some extensions after 60 names a minute."""
    REGISTRY_BUSY = "registry_busy"
    NO_ANSWER = "no_answer"


# The API then says "active", as for a name that is taken, and only the reason tells. It has no
# code for that. The reason of a name that is really taken differs per registry or is absent.
PROBLEM_REASONS: Final = (
    (re.compile(r"calls? limit|too many requests", re.IGNORECASE), Problem.CALLS_LIMIT),
    (re.compile(r"registry is busy", re.IGNORECASE), Problem.REGISTRY_BUSY),
)


@dataclass(frozen=True)
class Availability:
    name: DomainName
    status: str
    """As the API gives it, or "unknown" when it gave no answer; reason then says why."""
    reason: str
    price: Price | None
    """Registration price for the shortest period sold, excluding VAT."""
    is_premium: bool
    problem: Problem | None = None
    """Why the status is "unknown"."""

    @property
    def is_free(self) -> bool:
        return self.status == STATUS_FREE

    @property
    def is_registered(self) -> bool:
        return self.status == STATUS_REGISTERED

    @property
    def is_unknown(self) -> bool:
        return self.status == STATUS_UNKNOWN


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
        is_private_whois_enabled=raw.get("is_private_whois_enabled") is True,
        is_private_whois_allowed=raw.get("is_private_whois_allowed") is True,
        raw=raw,
    )


def list_domains(client: Client, pattern: str | None = None) -> list[Domain]:
    """All domains, or those whose name matches pattern (* is a wildcard)."""
    params: JsonObject = {"order_by.domain_name": "asc"}
    if pattern:
        params["domain_name_pattern"] = pattern if "*" in pattern else f"*{pattern}*"
    return [_parse(r) for r in client.list_all("domains", params)]


def get_domain(client: Client, domain: str, *, deleted: bool = False) -> Domain:
    """A domain in the account, or with deleted=True one that was removed from it."""
    want = parse_domain(domain)
    params: JsonObject = {"domain_name_pattern": want.name, "extension": want.extension}
    if deleted:
        params["is_deleted"] = True
    for raw in client.list_all("domains", params):
        found = _parse(raw)
        if parse_domain(str(found.name)) == want:
            return found
    raise NotFoundError(f"domain not found in this account: {domain}")


def get_domain_details(client: Client, domain: str) -> JsonObject:
    params = {"with_additional_data": True, "with_registry_statuses": True}
    return client.get(f"domains/{get_domain(client, domain).id}", params)


def get_auth_code(client: Client, domain: str) -> JsonObject:
    return client.get(f"domains/{get_domain(client, domain).id}/authcode")


def check_domain(
    client: Client,
    domains: Iterable[DomainName],
    *,
    timeout: float = TIMEOUT_SECONDS,
    on_result: Callable[[Availability], None] | None = None,
) -> list[Availability]:
    """Availability and price, in the order given.

    A name the API gives no answer about within timeout seconds gets the status "unknown", and
    so does one that it did not check, because of its limit on calls or a busy registry.
    Only when that goes for every name, this raises the error. on_result gets each answer as
    soon as it is there, in the thread that called this function.
    """
    _validate.timeout(timeout)
    wanted = list(dict.fromkeys(domains))
    found: dict[DomainName, Availability] = {}
    errors: list[OpenproviderError] = []

    def ask(names: Sequence[DomainName]) -> list[Availability]:
        body = {"domains": [n.as_json() for n in names], "with_price": True}
        data = client.request("POST", "domains/check", body=body, timeout=timeout)
        return _parse_availabilities(names, get_objects(data, "results"))

    def check(groups: Sequence[Sequence[DomainName]], *, is_first_try: bool) -> list[DomainName]:
        """Returns the names to ask about again, one by one."""
        failed: list[DomainName] = []
        pool = ThreadPoolExecutor(MAX_PARALLEL_CHECKS)
        try:
            futures = {pool.submit(ask, names): names for names in groups}
            for future in as_completed(futures):
                names = futures[future]
                try:
                    answers = future.result()
                    if is_first_try:
                        busy = [a.name for a in answers if a.problem is Problem.REGISTRY_BUSY]
                        failed += busy
                        answers = [a for a in answers if a.name not in busy]
                except AuthenticationError:
                    raise
                except (ApiError, TransportError, UnexpectedResponseError) as e:
                    is_limit = _is_calls_limit(e)
                    if len(names) > 1 and not is_limit:
                        failed += names
                        continue
                    errors.append(e)
                    problem = Problem.CALLS_LIMIT if is_limit else Problem.NO_ANSWER
                    answers = [
                        Availability(
                            n, STATUS_UNKNOWN, str(e), None, is_premium=False, problem=problem
                        )
                        for n in names
                    ]
                for answer in answers:
                    found[answer.name] = answer
                    if on_result:
                        on_result(answer)
        finally:
            # After Ctrl-C or an error, do not start the checks that are still waiting.
            pool.shutdown(cancel_futures=True)
        return failed

    client.ensure_login(timeout)
    # One bad name can spoil the answer for its group, so those are asked again one by one.
    failed = check(_groups(wanted), is_first_try=True)
    check([[name] for name in failed], is_first_try=False)
    if errors and all(a.is_unknown for a in found.values()):
        raise errors[0]
    return [found[name] for name in wanted]


def _is_calls_limit(error: OpenproviderError) -> bool:
    """Whether the API asks to slow down; more requests would only make it worse."""
    return isinstance(error, ApiError) and (
        error.code == CODE_CALLS_LIMIT or error.status == HTTPStatus.TOO_MANY_REQUESTS
    )


def _groups(names: Iterable[DomainName]) -> list[Sequence[DomainName]]:
    """Names to ask about in one request, all of the same registry."""
    by_extension: dict[str, list[DomainName]] = {}
    for name in names:
        by_extension.setdefault(name.extension, []).append(name)
    return [g for same in by_extension.values() for g in batched(same, NAMES_PER_CHECK)]


@dataclass(frozen=True)
class Quote:
    """Live prices for one domain and one year, excluding VAT."""

    register: Price
    renew: Price
    is_premium: bool


def get_price(client: Client, domain: str, operation: str, years: int = 1) -> tuple[Price, bool]:
    """What this exact name costs for a number of years, and whether it is a premium name.

    operation is "create", "renew", "transfer", "trade" or "restore".
    """
    name = parse_domain(domain)
    _validate.one_of(operation, PRICED_OPERATIONS, "operation")
    data = api.domains.get_price(
        client,
        domain_name=name.name,
        domain_extension=name.extension,
        operation=operation,
        period=_validate.years(years),
    )
    price = parse_price(get_object(data, "price"))
    if price is None:
        raise UnexpectedResponseError(f"no {operation} price for {name}")
    return price, data.get("is_premium") is True


def get_quote(client: Client, domain: str) -> Quote:
    """What this exact name costs, now and on renewal. Also right for premium names."""
    register_price, register_premium = get_price(client, domain, "create")
    renew_price, renew_premium = get_price(client, domain, "renew")
    return Quote(register_price, renew_price, register_premium or renew_premium)


def _parse_availabilities(
    names: Sequence[DomainName], results: Sequence[JsonObject]
) -> list[Availability]:
    if len(names) == 1:
        return [_parse_availability(names[0], results)]
    return [
        _parse_availability(n, [r for r in results if get_str(r, "domain").lower() == str(n)])
        for n in names
    ]


def _parse_availability(name: DomainName, results: Sequence[JsonObject]) -> Availability:
    """The answer about name; anything else is refused, as you may buy what it says is free."""
    if len(results) != 1:
        raise UnexpectedResponseError(f"{len(results)} answers about {name}")
    [raw] = results
    try:
        answered = parse_domain(get_str(raw, "domain"))
    except InvalidInputError as e:
        raise UnexpectedResponseError(f"an answer about {name} without its name") from e
    if answered != parse_domain(str(name)):
        raise UnexpectedResponseError(f"an answer about {answered} instead of {name}")
    status, reason = get_str(raw, "status"), get_str(raw, "reason")
    problem = None
    if status != STATUS_FREE:
        problem = next((p for pattern, p in PROBLEM_REASONS if pattern.search(reason)), None)
    return Availability(
        name=name,
        status=STATUS_UNKNOWN if problem else status,
        reason=reason,
        price=parse_price(get_object(raw, "price")),
        is_premium=raw.get("is_premium") is True,
        problem=problem,
    )


def parse_nameserver(text: str) -> Nameserver:
    """From "ns1.example.net", or with addresses "ns1.example.net=192.0.2.1,2001:db8::1"."""
    name, separator, rest = text.partition("=")
    addresses = rest.split(",") if separator else []
    ip = [a for a in addresses if ":" not in a]
    ip6 = [a for a in addresses if ":" in a]
    if len(ip) > 1 or len(ip6) > 1:
        raise InvalidInputError(f"at most one IPv4 and one IPv6 address: {text!r}")
    nameserver = Nameserver(
        _validate.domain_name(name, "nameserver"), next(iter(ip), None), next(iter(ip6), None)
    )
    _check_addresses(nameserver)
    return nameserver


def _check_addresses(nameserver: Nameserver) -> None:
    if nameserver.ip is not None:
        _validate.ip_address(nameserver.ip, IPv4Address, "IPv4")
    if nameserver.ip6 is not None:
        _validate.ip_address(nameserver.ip6, IPv6Address, "IPv6")


def _nameservers(nameservers: Sequence[str | Nameserver]) -> list[JsonObject]:
    parsed = [parse_nameserver(n) if isinstance(n, str) else n for n in nameservers]
    names = _validate.nameservers([n.name for n in parsed])
    for n in parsed:
        _check_addresses(n)
    return [
        given({"name": name, "seq_nr": i, "ip": n.ip, "ip6": n.ip6})
        for i, (name, n) in enumerate(zip(names, parsed, strict=True))
    ]


def _refuse_missing_glue(domain: DomainName, nameservers: Sequence[JsonObject]) -> None:
    """Without its address nobody can find a nameserver that is part of the domain itself."""
    for n in nameservers:
        name = _validate.domain_name(get_str(n, "name"), "nameserver")
        is_inside = f".{name}".endswith(f".{domain}")
        if is_inside and not (get_str(n, "ip") or get_str(n, "ip6")):
            raise InvalidInputError(
                f"{name} is part of {domain}, so it needs an address: {name}=192.0.2.1"
            )


def nameservers_in(change: Change) -> list[Nameserver]:
    """The nameservers that a change sets; none when it leaves them alone or uses a group."""
    return _read_nameservers(change.body or {})


def nameserver_difference(domain: Domain, change: Change) -> tuple[list[str], list[str]]:
    """What a change of this domain replaces and with what, as text; both empty if nothing."""
    old = domain.nameservers_in_full
    new = nameservers_in(change)
    if group := get_str(change.body or {}, "ns_group"):
        before = [f"group {domain.ns_group}"] if domain.ns_group else [n.name for n in old]
        return _only_in_one(before, [f"group {group}"])
    if not new:
        return [], []
    # The API can leave out addresses it knows, so those count only when the change has some.
    has_addresses = any(n.ip or n.ip6 for n in new)
    before = [(str(n) if has_addresses else n.name).lower() for n in old]
    return _only_in_one(before, [str(n) for n in new])


def _only_in_one(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    return [n for n in old if n not in new], [n for n in new if n not in old]


def _refuse_broken_dnssec(domain: Domain, fields: JsonObject) -> None:
    """The registry has the keys of the nameservers that go away."""
    names = {get_str(n, "name").lower().rstrip(".") for n in get_objects(fields, "name_servers")}
    is_other = (names and names != {n.lower() for n in domain.nameservers}) or (
        "ns_group" in fields and fields["ns_group"] != domain.ns_group
    )
    if is_other and domain.is_dnssec_enabled and "dnssec_keys" not in fields:
        raise DnssecError(
            f"DNSSEC is on for {domain.name}, so other nameservers can make it unreachable. "
            "Nothing sent; turn DNSSEC off first, or accept that"
        )


def update_domain(domain: Domain, fields: JsonObject, *, accept_dnssec: bool = False) -> Change:
    """Change any fields of api.domains.update_domain.

    accept_dnssec is needed for other nameservers while DNSSEC is on, unless the fields have
    the new dnssec_keys: when the new nameservers sign with the same keys, nothing breaks.
    """
    if not fields:
        raise InvalidInputError("nothing to change")
    if fixed := {"id", "domain"} & fields.keys():
        raise InvalidInputError(f"cannot be changed: {', '.join(sorted(fixed))}")
    if empty := [name for name, value in fields.items() if value is None]:
        raise InvalidInputError(f"no value for: {', '.join(empty)}")
    operations.check_values(api.domains.update_domain, {"id": domain.id, **fields})
    for name, value in fields.items():
        if name.endswith("_handle"):
            _validate.handle(str(value))
    if "autorenew" in fields:
        _validate.one_of(str(fields["autorenew"]), AUTORENEW, "autorenew")
    if "ns_group" in fields:
        _validate.text(str(fields["ns_group"]), "nameserver group")
        if "name_servers" in fields:
            raise InvalidInputError("give nameservers or a nameserver group, not both")
    if "name_servers" in fields:
        nameservers = get_objects(fields, "name_servers")
        _validate.nameservers([get_str(n, "name") for n in nameservers])
        for n in nameservers:
            if ip := get_str(n, "ip"):
                _validate.ip_address(ip, IPv4Address, "IPv4")
            if ip6 := get_str(n, "ip6"):
                _validate.ip_address(ip6, IPv6Address, "IPv6")
        _refuse_missing_glue(domain.name, nameservers)
    if not accept_dnssec:
        _refuse_broken_dnssec(domain, fields)
    if fields.get("is_private_whois_enabled") and not domain.is_private_whois_allowed:
        raise InvalidInputError(f"{domain.name}: .{domain.name.extension} has no private WHOIS")
    return Change("PUT", f"domains/{domain.id}", fields)


def set_nameservers(
    domain: Domain, nameservers: Sequence[str | Nameserver], *, accept_dnssec: bool = False
) -> Change:
    """accept_dnssec is needed while DNSSEC is on, see update_domain."""
    fields: JsonObject = {"name_servers": _nameservers(nameservers)}
    return update_domain(domain, fields, accept_dnssec=accept_dnssec)


def set_autorenew(domain: Domain, value: str) -> Change:
    """value is "on", "off" or "default"."""
    return update_domain(domain, {"autorenew": _validate.one_of(value, AUTORENEW, "autorenew")})


def set_lock(domain: Domain, locked: bool) -> Change:
    """Prevent transfers to another registrar, or allow them."""
    return update_domain(domain, {"is_locked": locked})


def set_private_whois(domain: Domain, enabled: bool) -> Change:
    """Hide the contacts from WHOIS, or show them."""
    return update_domain(domain, {"is_private_whois_enabled": enabled})


def renew_domain(
    domain: Domain, years: int = 1, *, accept_premium_fee: Decimal | None = None
) -> Change:
    """Pay for more years. This cannot be undone.

    accept_premium_fee is needed for a premium name: the price for all years together. After
    a NoAnswerError, look at the expiry date first: renewing twice costs twice.
    """
    return Change(
        "POST",
        f"domains/{domain.id}/renew",
        {"period": _validate.years(years)},
        check=_premium_check(str(domain.name), "renew", accept_premium_fee, years),
    )


def delete_domain(domain: Domain, *, skip_quarantine: bool = False, force: bool = False) -> Change:
    """Give up a domain.

    Most extensions keep it in quarantine for a while, in which you can restore it.
    skip_quarantine gives that up; force also deletes a domain with glue records.
    """
    return api.domains.delete_domain(
        domain.id, skip_soft_quarantine=skip_quarantine or None, force_delete=force or None
    )


def restore_domain(domain: Domain, *, accept_premium_fee: Decimal | None = None) -> Change:
    """Take back a deleted domain. This often costs far more than a renewal."""
    check = _premium_check(str(domain.name), "restore", accept_premium_fee)
    return replace(api.domains.restore_domain(domain.id), check=check)


def _premium_check(
    domain: str, operation: str, accepted: Decimal | None, years: int = 1
) -> Callable[[Client], None]:
    """Stops a change for a premium name, unless exactly its price was accepted."""

    def check(client: Client) -> None:
        price, is_premium = get_price(client, domain, operation, years)
        if is_premium and price.amount != accepted:
            raise PremiumNameError(
                f"{domain} is a premium name: {price} to {operation}. "
                "Nothing sent; agree to exactly that price first"
            )

    return check


def try_again_last_operation(domain: Domain, auth_code: str | None = None) -> Change:
    """Try the last operation again, after it failed at the registry."""
    if auth_code is not None:
        _validate.text(auth_code, "auth code")
    return api.domains.try_again_last_operation(domain.id, auth_code=auth_code)


def reset_auth_code(domain: Domain) -> Change:
    """Replace the transfer code; the old one stops working."""
    return Change("POST", f"domains/{domain.id}/authcode/reset", {})


@dataclass(frozen=True, kw_only=True)
class Settings:
    """How a domain is set up when it is registered, transferred or traded.

    Contacts are handles; those left out are the owner, except in a trade. The
    additional_data module tells which additional_data an extension needs.
    """

    owner: str
    admin: str | None = None
    tech: str | None = None
    billing: str | None = None
    autorenew: str | None = None
    """"on", "off" or "default", which follows the account."""
    nameservers: Sequence[str | Nameserver] = ()
    """A text as for parse_nameserver()."""
    ns_group: str | None = None
    additional_data: Mapping[str, str] = field(default_factory=dict)
    accept_premium_fee: Decimal | None = None
    """For a premium name: the price you agree to pay, excluding VAT."""
    private_whois: bool = False
    """Hide the contacts from WHOIS; not every extension allows it."""

    def __post_init__(self) -> None:
        _validate.handle(self.owner)
        for handle in (self.admin, self.tech, self.billing):
            if handle is not None:
                _validate.handle(handle)
        if self.autorenew is not None:
            _validate.one_of(self.autorenew, AUTORENEW, "autorenew")
        if self.ns_group is not None:
            _validate.text(self.ns_group, "nameserver group")
        for name, value in self.additional_data.items():
            _validate.printable(value, _validate.printable(name, "the name of extra data"))
        fee = self.accept_premium_fee
        if fee is not None and not (fee.is_finite() and fee > 0):
            raise InvalidInputError(f"not a price to agree to: {fee}")
        if self.nameservers and self.ns_group:
            raise InvalidInputError("give nameservers or a nameserver group, not both")
        if self.nameservers:
            _nameservers(self.nameservers)

    @property
    def handles(self) -> list[str]:
        """Every contact, once."""
        roles = (self.owner, self.admin, self.tech, self.billing)
        return list(dict.fromkeys(h for h in roles if h))

    def as_json(self) -> JsonObject:
        """For a domain that is new in the account."""
        return {
            "owner_handle": self.owner,
            "admin_handle": self.admin or self.owner,
            "tech_handle": self.tech or self.owner,
            "billing_handle": self.billing or self.owner,
            "autorenew": self.autorenew or "default",
            **self.extras(),
        }

    def extras(self) -> JsonObject:
        """What is only sent when it is given."""
        body: JsonObject = {}
        if self.private_whois:
            body["is_private_whois_enabled"] = True
        if self.additional_data:
            body["additional_data"] = dict(self.additional_data)
        if self.ns_group:
            body["ns_group"] = self.ns_group
        if self.accept_premium_fee is not None:
            body["accept_premium_fee"] = float(self.accept_premium_fee)
        if self.nameservers:
            body["name_servers"] = _nameservers(self.nameservers)
        return body


def create_domain(domain: str, settings: Settings, years: int = 1) -> Change:
    """Register a domain. This costs money and cannot be undone.

    Applying it raises PremiumNameError for a premium name, unless accept_premium_fee in the
    settings is exactly its price. After a NoAnswerError the domain may be registered.
    """
    name = parse_domain(domain)
    _refuse_missing_glue(name, get_objects(settings.extras(), "name_servers"))
    return Change(
        "POST",
        "domains",
        {"domain": name.as_json(), "period": _validate.years(years), **settings.as_json()},
        check=_premium_check(domain, "create", settings.accept_premium_fee),
    )


def transfer_domain(domain: str, settings: Settings, auth_code: str) -> Change:
    """Move a domain from another registrar to this account. This costs money.

    Without nameservers in the settings the domain keeps the ones it has.
    """
    _validate.text(auth_code, "auth code")
    name = parse_domain(domain)
    _refuse_missing_glue(name, get_objects(settings.extras(), "name_servers"))
    body = {"domain": name.as_json(), "auth_code": auth_code, **settings.as_json()}
    if not settings.nameservers and not settings.ns_group:
        body["import_nameservers_from_registry"] = True
    check = _premium_check(domain, "transfer", settings.accept_premium_fee)
    return Change("POST", "domains/transfer", body, check=check)


def trade_domain(domain: Domain, settings: Settings, auth_code: str | None = None) -> Change:
    """Change the owner of a domain, for extensions where the registry must do that.

    This can cost money; preflight.trade() tells how much.

    Contacts that are not in the settings stay as they are, and so does the rest.
    """
    if settings.private_whois:
        raise InvalidInputError("a change of owner cannot set private WHOIS")
    if settings.owner == get_str(domain.raw, "owner_handle"):
        raise InvalidInputError(f"{settings.owner} already owns {domain.name}")
    _refuse_broken_dnssec(domain, settings.extras())
    _refuse_missing_glue(domain.name, get_objects(settings.extras(), "name_servers"))
    contacts = {
        "owner_handle": settings.owner,
        "admin_handle": settings.admin or get_str(domain.raw, "admin_handle"),
        "tech_handle": settings.tech or get_str(domain.raw, "tech_handle"),
        "billing_handle": settings.billing or get_str(domain.raw, "billing_handle"),
        "autorenew": settings.autorenew or domain.autorenew,
    }
    body: JsonObject = {
        "domain": domain.name.as_json(),
        **{name: value for name, value in contacts.items() if value},
        **settings.extras(),
    }
    body.pop("accept_premium_fee", None)  # the API has no such field here; only we check it
    if auth_code is not None:
        body["auth_code"] = _validate.text(auth_code, "auth code")
    check = _premium_check(str(domain.name), "trade", settings.accept_premium_fee)
    return Change("POST", "domains/trade", body, check=check)


def approve_transfer(domain: Domain) -> Change:
    """Let a domain go to another registrar. This cannot be undone."""
    return api.domains.approve_transfer(domain.id, approve=1)


def send_foa1(domain: Domain) -> Change:
    """Send the owner the email that asks to confirm the transfer (FOA1) again."""
    return api.domains.send_foa1(domain.id)
