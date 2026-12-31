"""DNS zones and records."""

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
TYPES_WITH_HOST: Final = ("CNAME", "MX", "NS")
NULL_MX: Final = "."
"""MX value of a domain that accepts no email."""


def zone_name(zone: str) -> str:
    """The name as the API has it; refuses what cannot be a zone."""
    return _validate.domain_name(zone, "zone name")


def relative_name(name: str, zone: str) -> str:
    """Name relative to the zone: "www.example.com" is "www", the apex is ""."""
    name = name.rstrip(".").lower()
    if name in (APEX, "", zone):
        return ""
    return name.removesuffix(f".{zone}")


def list_zones(client: Client) -> list[JsonObject]:
    return client.list_all("dns/zones")


def list_zone_records(client: Client, zone: str) -> list[JsonObject]:
    return client.list_all(f"dns/zones/{zone_name(zone)}/records")


def find_records(
    client: Client, zone: str, record_type: str, name: str, value: str | None = None
) -> list[JsonObject]:
    zone = zone_name(zone)

    def matches(record: JsonObject) -> bool:
        return (
            get_str(record, "type").upper() == record_type.upper()
            and relative_name(get_str(record, "name"), zone) == relative_name(name, zone)
            # The API stores TXT values wrapped in double quotes.
            and (value is None or get_str(record, "value").strip('"') == value.strip('"'))
        )

    return [r for r in list_zone_records(client, zone) if matches(r)]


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
    if not record_type.isalnum():
        raise InvalidInputError(f"not a record type: {record_type!r}")
    relative = relative_name(name, zone_name(zone))
    record: JsonObject = {
        "type": record_type,
        "name": _validate.record_name(relative) if relative else "",
        "value": _record_value(record_type, value),
        "ttl": _validate.whole_number(ttl, "ttl", 1, _validate.MAX_TTL),
    }
    if priority is not None:
        record["prio"] = _validate.whole_number(priority, "priority", 0, _validate.MAX_PRIORITY)
    elif record_type == "MX":
        raise InvalidInputError("an MX record needs a priority, such as 10")
    return record


def _record_value(record_type: str, value: str) -> str:
    if record_type == "A":
        return _validate.ip_address(value, IPv4Address, "IPv4")
    if record_type == "AAAA":
        return _validate.ip_address(value, IPv6Address, "IPv6")
    if record_type in TYPES_WITH_HOST and (record_type, value) != ("MX", NULL_MX):
        return _validate.record_name(value, "host name")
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
    if not old:
        return add_records(zone, new)
    return _update(zone, {"remove": [removal(r, zone) for r in old], "add": list(new)})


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
