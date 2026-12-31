"""DNS zones and records."""

import re
from collections.abc import Sequence
from ipaddress import IPv4Address, IPv6Address
from typing import Final

from . import _validate, api
from ._json import JsonObject, get_str
from .api.dns import NsGroupNameServersSet
from .client import Change, Client
from .domains import parse_domain
from .errors import InvalidInputError, NotFoundError

DEFAULT_TTL: Final = 3600
APEX: Final = "@"
TYPES_WITH_PRIORITY: Final = ("MX", "SRV")
RECORD_TYPES: Final = (
    *("A", "AAAA", "CAA", "CNAME", "MX", "NS", "SPF", "SRV", "SSHFP", "TLSA", "TXT"),
)
VALUE_FORMATS: Final = {
    "SRV": (r"\d{1,5} \d{1,5} \S+", "weight port host, as in 5 5060 sip.example.com"),
    "CAA": (r"\d{1,3} [A-Za-z0-9]+ .+", 'flags tag value, as in 0 issue "letsencrypt.org"'),
}
TYPES_WITH_HOST: Final = ("CNAME", "MX", "NS")
NULL_MX: Final = "."
"""MX value of a domain that accepts no email."""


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


def list_zones(client: Client) -> list[JsonObject]:
    return client.list_all("dns/zones")


def list_zone_records(client: Client, zone: str) -> list[JsonObject]:
    return client.list_all(f"dns/zones/{zone_name(zone)}/records")


def find_records(
    client: Client, zone: str, record_type: str, name: str, value: str | None = None
) -> list[JsonObject]:
    zone = zone_name(zone)
    wanted_name = _relative_input(name, zone)

    def matches(record: JsonObject) -> bool:
        return (
            get_str(record, "type").upper() == record_type.upper()
            and relative_name(get_str(record, "name"), zone) == wanted_name
            and (value is None or _same_value(record_type, get_str(record, "value"), value))
        )

    return [r for r in list_zone_records(client, zone) if matches(r)]


def _relative_input(name: str, zone: str) -> str:
    """An empty name is refused: it could be an unset variable in a script, not the apex."""
    if not name.strip():
        raise InvalidInputError(f"the record name is empty; use {APEX} for the zone itself")
    relative = relative_name(name, zone)
    return _validate.record_name(relative) if relative else ""


def _same_value(record_type: str, one: str, other: str) -> bool:
    if record_type.upper() in TYPES_WITH_HOST:
        return _validate.to_ascii(one) == _validate.to_ascii(other)
    # The API stores TXT values wrapped in double quotes.
    return one.strip('"') == other.strip('"')


def make_record(
    zone: str,
    record_type: str,
    name: str,
    value: str,
    ttl: int = DEFAULT_TTL,
    priority: int | None = None,
) -> JsonObject:
    """A record to add. The value must fit the type, for the types that are checked here."""
    record_type = record_type.upper()
    _validate.one_of(record_type, RECORD_TYPES, "record type")
    relative = _relative_input(name, zone_name(zone))
    if record_type == "CNAME" and not relative:
        raise InvalidInputError("a CNAME cannot be at the zone itself; use an A or AAAA record")
    if (priority is None) == (record_type in TYPES_WITH_PRIORITY):
        needed = "needs a priority, such as 10" if priority is None else "has no priority"
        raise InvalidInputError(f"a record of type {record_type} {needed}")
    record: JsonObject = {
        "type": record_type,
        "name": relative,
        "value": _record_value(record_type, value),
        "ttl": _validate.whole_number(ttl, "ttl", 1, _validate.MAX_TTL),
    }
    if priority is not None:
        record["prio"] = _validate.whole_number(priority, "priority", 0, _validate.MAX_PRIORITY)
    return record


def _record_value(record_type: str, value: str) -> str:
    if record_type == "A":
        return _validate.ip_address(value, IPv4Address, "IPv4")
    if record_type == "AAAA":
        return _validate.ip_address(value, IPv6Address, "IPv6")
    if record_type in TYPES_WITH_HOST and (record_type, value) != ("MX", NULL_MX):
        return _validate.host_name(value)
    if record_type in VALUE_FORMATS:
        pattern, example = VALUE_FORMATS[record_type]
        if not re.fullmatch(pattern, value):
            raise InvalidInputError(f"write the value of {record_type} as {example}")
    return _validate.text(value, "record value")


def removal(record: JsonObject, zone: str) -> JsonObject:
    """A listed record in the form the API accepts for removal.

    With "ttl" the API reports success but removes nothing, and it rejects full names.
    """
    result = {k: record[k] for k in ("type", "value", "prio") if record.get(k) is not None}
    result["name"] = relative_name(get_str(record, "name"), zone_name(zone))
    if result.get("prio") == 0 and result.get("type") not in TYPES_WITH_PRIORITY:
        del result["prio"]
    return result


def _update(zone: str, records: JsonObject) -> Change:
    zone = zone_name(zone)
    return Change("PUT", f"dns/zones/{zone}", {"name": zone, "records": records})


def add_records(zone: str, records: Sequence[JsonObject]) -> Change:
    if not records:
        raise InvalidInputError("no records to add")
    return _update(zone, {"add": list(records)})


def remove_records(zone: str, records: Sequence[JsonObject]) -> Change:
    """Remove records as returned by find_records()."""
    if not records:
        raise NotFoundError("no matching record")
    return _update(zone, {"remove": [removal(r, zone) for r in records]})


def replace_records(zone: str, old: Sequence[JsonObject], new: Sequence[JsonObject]) -> Change:
    """Replace records as returned by find_records(). Those that stay the same are left alone."""
    if not new:
        raise InvalidInputError("no records to put in place; use remove_records")
    remove, add = difference(zone, old, new)
    if not remove and not add:
        raise InvalidInputError("nothing to change")
    changes = {"remove": [removal(r, zone) for r in remove], "add": add}
    return _update(zone, {name: records for name, records in changes.items() if records})


def difference(
    zone: str, old: Sequence[JsonObject], new: Sequence[JsonObject]
) -> tuple[list[JsonObject], list[JsonObject]]:
    """Which old records have to go, and which new ones are not there yet."""

    def key(record: JsonObject) -> tuple[str, ...]:
        record_type, value = get_str(record, "type"), get_str(record, "value")
        value = _validate.to_ascii(value) if record_type in TYPES_WITH_HOST else value.strip('"')
        priority = get_str(record, "prio") if record_type in TYPES_WITH_PRIORITY else ""
        name = relative_name(get_str(record, "name"), zone_name(zone))
        return record_type, name, value, get_str(record, "ttl"), priority

    before, after = {key(r): r for r in old}, {key(r): r for r in new}
    return (
        [r for k, r in before.items() if k not in after],
        [r for k, r in after.items() if k not in before],
    )


def create_zone(zone: str, template: str | None = None) -> Change:
    body: JsonObject = {"domain": parse_domain(zone).as_json(), "type": "master"}
    if template:
        body["template_name"] = template
    return Change("POST", "dns/zones", body)


def delete_zone(zone: str) -> Change:
    """Remove a zone with all its records."""
    return api.dns.delete_zone(zone_name(zone))


def list_groups(client: Client) -> list[JsonObject]:
    """Nameserver groups: named sets of nameservers to use for many domains."""
    return api.dns.list_groups(client)


def create_group(name: str, nameservers: Sequence[str]) -> Change:
    _validate.text(name, "group name")
    return api.dns.create_group(ns_group=name, name_servers=_name_servers(nameservers))


def update_group(name: str, nameservers: Sequence[str]) -> Change:
    """Replace the nameservers of a group, for every domain that uses it."""
    _validate.text(name, "group name")
    return api.dns.update_group(name, name_servers=_name_servers(nameservers))


def delete_group(name: str) -> Change:
    return api.dns.delete_group(_validate.text(name, "group name"))


def _name_servers(names: Sequence[str]) -> list[NsGroupNameServersSet]:
    return [{"name": name, "seq_nr": i} for i, name in enumerate(_validate.nameservers(names))]
