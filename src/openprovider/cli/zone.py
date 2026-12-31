"""Commands for DNS zones, their records, and nameserver groups."""

import argparse
import sys

from .. import dns, preflight
from .._json import JsonObject, get_objects, get_str
from ..client import Client
from .output import NO_COST, require, run_change, show_json


def cmd_zones(client: Client, args: argparse.Namespace) -> None:
    rows = dns.list_zones(client)
    if args.json:
        return show_json(rows)
    for z in rows:
        print(f"{get_str(z, 'name'):35} {get_str(z, 'type'):7} {get_str(z, 'provider')}")


def cmd_dns(client: Client, args: argparse.Namespace) -> None:
    zone = dns.zone_name(args.zone)
    rows = dns.list_zone_records(client, zone)
    if args.type:
        rows = [r for r in rows if get_str(r, "type").upper() == args.type.upper()]
    if args.json:
        return show_json(rows)

    def name(record: JsonObject) -> str:
        return dns.relative_name(get_str(record, "name"), zone)

    for r in sorted(rows, key=lambda r: (get_str(r, "type"), name(r))):
        record_type = get_str(r, "type")
        prio = get_str(r, "prio") if record_type in dns.TYPES_WITH_PRIORITY else ""
        print(
            f"{record_type:6} {name(r) or dns.APEX:30} {get_str(r, 'ttl'):>6} {prio:>3}  "
            f"{get_str(r, 'value')}"
        )


def cmd_dns_add(client: Client, args: argparse.Namespace) -> None:
    record = dns.make_record(args.zone, args.type, args.name, args.value, args.ttl, args.prio)
    require(preflight.new_record(client, args.zone, record))
    run_change(client, args, dns.add_records(args.zone, [record]), NO_COST)


def cmd_dns_rm(client: Client, args: argparse.Namespace) -> None:
    found = dns.find_records(client, args.zone, args.type, args.name, args.value)
    if len(found) > 1 and not args.all:
        for r in found:
            print("  ", dns.removal(r, args.zone), file=sys.stderr)
        raise ValueError(f"{len(found)} records match; give the value or pass --all")
    run_change(client, args, dns.remove_records(args.zone, found), NO_COST)


def cmd_dns_set(client: Client, args: argparse.Namespace) -> None:
    old = dns.find_records(client, args.zone, args.type, args.name)
    new = [
        dns.make_record(args.zone, args.type, args.name, v, args.ttl, args.prio)
        for v in args.values
    ]
    if dns.difference(args.zone, old, new) == ([], []):
        print("nothing to change", file=sys.stderr)
        return
    run_change(client, args, dns.replace_records(args.zone, old, new), NO_COST)


def cmd_zone_create(client: Client, args: argparse.Namespace) -> None:
    require(preflight.new_zone(client, args.zone))
    run_change(client, args, dns.create_zone(args.zone, args.template), NO_COST)


def cmd_zone_rm(client: Client, args: argparse.Namespace) -> None:
    count = len(dns.list_zone_records(client, args.zone))
    print(f"{dns.zone_name(args.zone)}: {count} records will be lost", file=sys.stderr)
    run_change(client, args, dns.delete_zone(args.zone), NO_COST)


def cmd_nsgroups(client: Client, args: argparse.Namespace) -> None:
    rows = dns.list_groups(client)
    if args.json:
        return show_json(rows)
    for g in rows:
        names = " ".join(get_str(n, "name") for n in get_objects(g, "name_servers"))
        print(f"{get_str(g, 'ns_group'):25} {names}")


def cmd_nsgroup_add(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, dns.create_group(args.name, args.nameservers), NO_COST)


def cmd_nsgroup_set(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, dns.update_group(args.name, args.nameservers), NO_COST)


def cmd_nsgroup_rm(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, dns.delete_group(args.name), NO_COST)
