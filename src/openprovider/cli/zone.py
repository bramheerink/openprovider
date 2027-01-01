"""Commands for DNS zones, their records, and nameserver groups."""

import argparse
import sys

from .. import dns, domains, preflight
from ..client import Client
from .completion import GROUPS, ZONES, remember
from .output import NO_COST, readable, require, run_change, show_difference, show_json, show_line


def cmd_zones(client: Client, args: argparse.Namespace) -> None:
    rows = dns.list_zones(client)
    remember(client, ZONES, {z.name: z.type for z in rows})
    if args.json:
        return show_json([z.raw for z in rows])
    for z in rows:
        show_line(f"{z.name:35} {z.type:7} {z.provider}{readable(z.name)}")


def cmd_dns(client: Client, args: argparse.Namespace) -> None:
    rows = dns.list_zone_records(client, args.zone)
    if args.type:
        rows = [r for r in rows if r.type == args.type.upper()]
    if args.json:
        return show_json([r.raw for r in rows])
    for r in sorted(rows, key=lambda r: (r.type, r.name)):
        priority = "" if r.priority is None else r.priority
        show_line(f"{r.type:6} {r.name or dns.APEX:30} {r.ttl:>6} {priority:>3}  {r.value}")


def cmd_dns_add(client: Client, args: argparse.Namespace) -> None:
    record = dns.make_record(args.zone, args.type, args.name, args.value, args.ttl, args.prio)
    require(preflight.new_record(client, args.zone, record))
    run_change(client, args, dns.add_records(args.zone, [record]), NO_COST)


def cmd_dns_rm(client: Client, args: argparse.Namespace) -> None:
    found = dns.find_records(client, args.zone, args.type, args.name, args.value)
    if len(found) > 1 and not args.all:
        for r in found:
            show_line(f"   {r}", sys.stderr)
        raise ValueError(f"{len(found)} records match; give the value or pass --all")
    run_change(client, args, dns.remove_records(args.zone, found), NO_COST)


def cmd_dns_set(client: Client, args: argparse.Namespace) -> None:
    old = dns.find_records(client, args.zone, args.type, args.name)

    def ttl(value: str) -> int:
        """As asked; otherwise what the record has now, or its neighbours."""
        if args.ttl is not None:
            return int(args.ttl)
        same = [r for r in old if r.has_value(value)]
        return next((r.ttl for r in (*same, *old) if r.ttl), dns.DEFAULT_TTL)

    new = [
        dns.make_record(args.zone, args.type, args.name, v, ttl(v), args.prio) for v in args.values
    ]
    if dns.difference(old, new) == ([], []):
        show_line("nothing to change", sys.stderr)
        return
    change = dns.replace_records(args.zone, old, new)
    require(preflight.replaced_records(client, args.zone, old, new))
    run_change(client, args, change, NO_COST)


def cmd_zone_create(client: Client, args: argparse.Namespace) -> None:
    require(preflight.new_zone(client, args.zone))
    run_change(client, args, dns.create_zone(args.zone, args.template), NO_COST)


def cmd_zone_rm(client: Client, args: argparse.Namespace) -> None:
    count = len(dns.list_zone_records(client, args.zone))
    show_line(f"{dns.zone_name(args.zone)}: {count} records will be lost", sys.stderr)
    run_change(client, args, dns.delete_zone(args.zone), NO_COST)


def cmd_nsgroups(client: Client, args: argparse.Namespace) -> None:
    rows = dns.list_groups(client)
    remember(client, GROUPS, {g.name: " ".join(g.nameservers) for g in rows})
    if args.json:
        return show_json([g.raw for g in rows])
    for g in rows:
        show_line(f"{g.name:25} {' '.join(g.nameservers)}")


def cmd_nsgroup_add(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, dns.create_group(args.name, args.nameservers), NO_COST)


def cmd_nsgroup_set(client: Client, args: argparse.Namespace) -> None:
    change = dns.update_group(args.name, args.nameservers, accept_dnssec=args.accept_dnssec)
    old = next((g.nameservers for g in dns.list_groups(client) if g.name == args.name), ())
    show_difference([n.lower() for n in old], [n.name for n in domains.nameservers_in(change)])
    require(preflight.group_nameservers(client, args.name, accept_dnssec=args.accept_dnssec))
    run_change(client, args, change, NO_COST)


def cmd_nsgroup_rm(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, dns.delete_group(args.name), NO_COST)
