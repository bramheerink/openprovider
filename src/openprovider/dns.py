"""DNS zones and records."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv6Address
from typing import Final

from . import _validate, api
from ._json import JsonObject, get_int, get_objects, get_str, given
from .api.dns import NsGroupNameServersSet
from .client import Change, Client
from .domains import list_domains, parse_domain
from .errors import DnssecError, InvalidInputError, NotFoundError

DEFAULT_TTL: Final = 3600
APEX: Final = "@"
TYPES_WITH_PRIORITY: Final = ("MX", "SRV")
RECORD_TYPES: Final = (
    *("A", "AAAA", "CAA", "CNAME", "MX", "NS", "SPF", "SRV", "SSHFP", "TLSA", "TXT"),
)
VALUE_FORMATS: Final = {
    "SRV": (r"(\d{1,5}) (\d{1,5}) (\S+)", "weight port host, as in 5 5060 sip.example.com"),
    "CAA": (r"(\d{1,3}) ([A-Za-z0-9]+) (.+)", 'flags tag value, as in 0 issue "letsencrypt.org"'),
}
TYPES_WITH_HOST: Final = ("CNAME", "MX", "NS")
NO_HOST: Final = "."
"""In an MX record: no email is accepted. In an SRV record: there is no such service."""


def zone_name(zone: str) -> str:
    """The name as the API has it; refuses what cannot be a zone."""
    return _validate.domain_name(zone, "zone name")


def relative_name(name: str, zone: str) -> str:
    """Name relative to the zone: "www.example.com" is "www", the apex is ""."""
    zone = _validate.to_ascii(zone)
    relative = _validate.to_ascii(name)
    if relative in (APEX, "", zone):
        return ""
    if name.endswith(".") and not relative.endswith(f".{zone}"):
        raise InvalidInputError(f"{name!r} is not in the zone {zone}")
    return relative.removesuffix(f".{zone}")


@dataclass(frozen=True)
class Record:
    """A DNS record. make_record() makes one from what a person writes."""

    type: str
    name: str
    """Relative to the zone, so "www"; empty for the zone itself."""
    value: str
    ttl: int = DEFAULT_TTL
    priority: int | None = None
    raw: JsonObject = field(default_factory=dict, repr=False, compare=False)
    """The full API response, for a record that was listed."""

    def __str__(self) -> str:
        priority = "" if self.priority is None else f" (priority {self.priority})"
        return f"{self.type} {self.name or APEX} {self.value}{priority}"

    def has_value(self, value: str) -> bool:
        """Whether value is another way to write the value of this record."""
        return _comparable(self.type, self.value) == _comparable(self.type, value)

    def is_same_as(self, other: "Record") -> bool:
        return self.has_value(other.value) and replace(self, value="") == replace(other, value="")


def _comparable(record_type: str, value: str) -> str:
    if record_type in TYPES_WITH_HOST:
        return _validate.to_ascii(value)
    if record_type == "SRV":
        numbers, _, host = value.rpartition(" ")
        return f"{numbers} {_validate.to_ascii(host)}"
    if record_type == "AAAA":
        try:
            return str(IPv6Address(value))
        except ValueError:
            return value
    return value.strip('"')  # the API stores TXT values wrapped in double quotes


def _parse(raw: JsonObject, zone: str) -> Record:
    record_type = get_str(raw, "type").upper()
    priority = get_int(raw, "prio", 0)
    return Record(
        type=record_type,
        name=relative_name(get_str(raw, "name"), zone),
        value=get_str(raw, "value"),
        ttl=get_int(raw, "ttl", DEFAULT_TTL),
        # The API gives priority 0 to types that have none.
        priority=priority if priority or record_type in TYPES_WITH_PRIORITY else None,
        raw=raw,
    )


@dataclass(frozen=True)
class Zone:
    """A DNS zone in the account. The full API response is in raw."""

    name: str
    type: str
    """Such as "master"."""
    provider: str
    raw: JsonObject = field(repr=False, compare=False)


def list_zones(client: Client) -> list[Zone]:
    return [
        Zone(get_str(z, "name"), get_str(z, "type"), get_str(z, "provider"), z)
        for z in client.list_all("dns/zones")
    ]


def list_zone_records(client: Client, zone: str) -> list[Record]:
    zone = zone_name(zone)
    return [_parse(r, zone) for r in client.list_all(f"dns/zones/{zone}/records")]


def find_records(
    client: Client, zone: str, record_type: str, name: str, value: str | None = None
) -> list[Record]:
    relative = _relative_input(name, zone_name(zone))
    return [
        r
        for r in list_zone_records(client, zone)
        if (r.type, r.name) == (record_type.upper(), relative)
        and (value is None or r.has_value(value))
    ]


def _relative_input(name: str, zone: str) -> str:
    """An empty name is refused: it could be an unset variable in a script, not the apex."""
    if not name.strip():
        raise InvalidInputError(f"the record name is empty; use {APEX} for the zone itself")
    relative = relative_name(name, zone)
    return _validate.record_name(relative) if relative else ""


def make_record(
    zone: str,
    record_type: str,
    name: str,
    value: str,
    ttl: int = DEFAULT_TTL,
    priority: int | None = None,
) -> Record:
    """A record to add. name is as in "www", "www.example.com" or "@" for the zone itself."""
    relative = _relative_input(name, zone_name(zone))
    return _checked(Record(record_type.upper(), relative, value, ttl, priority))


def _checked(record: Record) -> Record:
    """The record as the API wants it; refuses what cannot be right for its type."""
    _validate.one_of(record.type, RECORD_TYPES, "record type")
    if record.type == "CNAME" and not record.name:
        raise InvalidInputError("a CNAME cannot be at the zone itself; use an A or AAAA record")
    if (record.priority is None) == (record.type in TYPES_WITH_PRIORITY):
        needed = "needs a priority, such as 10" if record.priority is None else "has no priority"
        raise InvalidInputError(f"a record of type {record.type} {needed}")
    if record.priority is not None:
        _validate.whole_number(record.priority, "priority", 0, _validate.MAX_UINT16)
    _validate.whole_number(record.ttl, "ttl", 1, _validate.MAX_TTL)
    name = _validate.record_name(record.name) if record.name else ""
    return replace(record, name=name, value=_checked_value(record.type, record.value))


def _checked_value(record_type: str, value: str) -> str:
    if record_type == "A":
        return _validate.ip_address(value, IPv4Address, "IPv4")
    if record_type == "AAAA":
        return _validate.ip_address(value, IPv6Address, "IPv6")
    if record_type in TYPES_WITH_HOST and (record_type, value) != ("MX", NO_HOST):
        return _validate.host_name(value)
    if record_type in VALUE_FORMATS:
        pattern, example = VALUE_FORMATS[record_type]
        match = re.fullmatch(pattern, value, re.ASCII)
        if not match:
            raise InvalidInputError(f"write the value of {record_type} as {example}")
        if record_type == "CAA":
            _validate.whole_number(int(match[1]), "flags", 0, _validate.MAX_BYTE)
        else:
            _validate.whole_number(int(match[1]), "weight", 0, _validate.MAX_UINT16)
            _validate.whole_number(int(match[2]), "port", 0, _validate.MAX_UINT16)
            host = match[3] if match[3] == NO_HOST else _validate.host_name(match[3])
            return f"{match[1]} {match[2]} {host}"
    # Openprovider itself splits a TXT value of more than 255 characters.
    if value.count('"') % 2:
        raise InvalidInputError(f"a quote is missing in the record value: {value!r}")
    return _validate.text(value, "record value")


def _addition(record: Record) -> JsonObject:
    record = _checked(record)
    fields = {"type": record.type, "name": record.name, "value": record.value, "ttl": record.ttl}
    return given({**fields, "prio": record.priority})


def _removal(record: Record) -> JsonObject:
    """Without "ttl": with it the API reports success but removes nothing."""
    fields = {"type": record.type, "name": record.name, "value": record.value}
    return given({**fields, "prio": record.priority})


def _update(zone: str, *, remove: Sequence[Record] = (), add: Sequence[Record] = ()) -> Change:
    zone = zone_name(zone)
    changes = {"remove": [_removal(r) for r in remove], "add": [_addition(r) for r in add]}
    records = {name: rows for name, rows in changes.items() if rows}
    return Change("PUT", f"dns/zones/{zone}", {"name": zone, "records": records})


def add_records(zone: str, records: Sequence[Record]) -> Change:
    """Add records and leave the others alone.

    Only these are compared for a CNAME conflict; preflight.new_record() looks at the zone too.
    """
    if not records:
        raise InvalidInputError("no records to add")
    _refuse_cname_beside_others(records)
    return _update(zone, add=records)


def remove_records(zone: str, records: Sequence[Record]) -> Change:
    """Remove records as returned by find_records()."""
    if not records:
        raise NotFoundError("no matching record")
    return _update(zone, remove=records)


def replace_records(zone: str, old: Sequence[Record], new: Sequence[Record]) -> Change:
    """Replace records as returned by find_records(). Those that stay the same are left alone."""
    if not new:
        raise InvalidInputError("no records to put in place; use remove_records")
    _refuse_cname_beside_others(new)
    remove, add = difference(old, new)
    if not remove and not add:
        raise InvalidInputError("nothing to change")
    return _update(zone, remove=remove, add=add)


def cname_conflict(records: Sequence[Record]) -> str | None:
    """The first name with a CNAME and something else; DNS does not allow that."""
    for cname in records:
        if cname.type == "CNAME" and any(
            r.name == cname.name and not (r.type == "CNAME" and r.has_value(cname.value))
            for r in records
        ):
            return cname.name or APEX
    return None


def _refuse_cname_beside_others(records: Sequence[Record]) -> None:
    name = cname_conflict(records)
    if name:
        raise InvalidInputError(f"a CNAME must be the only record at {name}")


def difference(old: Sequence[Record], new: Sequence[Record]) -> tuple[list[Record], list[Record]]:
    """Which old records have to go, and which new ones are not there yet."""
    remove = [o for o in old if not any(o.is_same_as(n) for n in new)]
    add: list[Record] = []
    for record in new:
        if not any(record.is_same_as(r) for r in (*old, *add)):
            add.append(record)
    return remove, add


def create_zone(zone: str, template: str | None = None) -> Change:
    """Create a zone, with the records of a template if you name one."""
    body: JsonObject = {"domain": parse_domain(zone).as_json(), "type": "master"}
    if template is not None:
        body["template_name"] = _validate.text(template, "template name")
    return Change("POST", "dns/zones", body)


def delete_zone(zone: str) -> Change:
    """Remove a zone with all its records. This cannot be undone."""
    return api.dns.delete_zone(zone_name(zone))


@dataclass(frozen=True)
class NameserverGroup:
    """A named set of nameservers to use for many domains. The full API response is in raw."""

    name: str
    nameservers: tuple[str, ...]
    raw: JsonObject = field(repr=False, compare=False)


def list_groups(client: Client) -> list[NameserverGroup]:
    return [
        NameserverGroup(
            name=get_str(g, "ns_group"),
            nameservers=tuple(get_str(n, "name") for n in get_objects(g, "name_servers")),
            raw=g,
        )
        for g in api.dns.list_groups(client)
    ]


def create_group(name: str, nameservers: Sequence[str]) -> Change:
    """Name a set of nameservers, to use for many domains."""
    _validate.text(name, "group name")
    return api.dns.create_group(ns_group=name, name_servers=_name_servers(nameservers))


def update_group(name: str, nameservers: Sequence[str], *, accept_dnssec: bool = False) -> Change:
    """Replace the nameservers of a group, for every domain that uses it.

    accept_dnssec is needed when one of those has DNSSEC on, as the change can break it.
    """
    _validate.text(name, "group name")
    change = api.dns.update_group(name, name_servers=_name_servers(nameservers))

    def check(client: Client) -> None:
        if signed := signed_domains(client, name):
            raise DnssecError(
                f"DNSSEC is on for {len(signed)} domains with group {name}, so other nameservers "
                f"can make them unreachable: {', '.join(signed)}. Nothing sent"
            )

    return change if accept_dnssec else replace(change, check=check)


def signed_domains(client: Client, group: str) -> list[str]:
    """The domains with this nameserver group that have DNSSEC on."""
    return [
        str(d.name) for d in list_domains(client) if d.ns_group == group and d.is_dnssec_enabled
    ]


def delete_group(name: str) -> Change:
    """Remove a nameserver group."""
    return api.dns.delete_group(_validate.text(name, "group name"))


def _name_servers(names: Sequence[str]) -> list[NsGroupNameServersSet]:
    return [{"name": name, "seq_nr": i} for i, name in enumerate(_validate.nameservers(names))]
