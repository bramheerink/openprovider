"""Commands for the domains in the account, and to get new ones."""

import argparse
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Final

from .. import api, domains, operations, preflight
from .._json import JsonObject, get_objects, get_str
from ..client import Client
from ..errors import DnssecError
from .output import (
    NO_COST,
    UNKNOWN_COST,
    refuse_secrets,
    require,
    run_change,
    show_difference,
    show_json,
    show_line,
    show_object,
)
from .stdin import read_auth_code

OPENPROVIDER: Final = "openprovider"  # in the names of its nameservers


def settings(args: argparse.Namespace) -> domains.Settings:
    return domains.Settings(
        owner=args.owner,
        admin=args.admin,
        tech=args.tech,
        billing=args.billing,
        autorenew=args.autorenew,
        nameservers=args.ns,
        ns_group=args.ns_group,
        private_whois=args.privacy,
        accept_premium_fee=args.accept_premium,
        additional_data=operations.split_values(args.data),
    )


def cmd_register(client: Client, args: argparse.Namespace) -> None:
    register(client, args, args.domain, args.period)


def register(client: Client, args: argparse.Namespace, name: str, years: int) -> None:
    """Check and show the cost, ask, and register."""
    chosen = settings(args)
    require(preflight.registration(client, name, chosen, years=years, max_renew=args.max_renew))
    run_change(client, args, domains.create_domain(name, chosen, years), None)


def cmd_transfer(client: Client, args: argparse.Namespace) -> None:
    chosen = settings(args)
    require(preflight.transfer(client, args.domain, chosen, max_renew=args.max_renew))
    if args.dry_run and args.auth_code is None:
        auth_code = "not needed to try"  # shown as ***, like every code
    else:
        auth_code = read_auth_code(args.auth_code)
    run_change(client, args, domains.transfer_domain(args.domain, chosen, auth_code), None)


def cmd_transfer_approve(client: Client, args: argparse.Namespace) -> None:
    run_change(
        client, args, domains.approve_transfer(domains.get_domain(client, args.domain)), NO_COST
    )


def cmd_transfer_email(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, domains.send_foa1(domains.get_domain(client, args.domain)), NO_COST)


def cmd_trade(client: Client, args: argparse.Namespace) -> None:
    chosen = settings(args)
    auth_code = None if args.auth_code is None else read_auth_code(args.auth_code)
    require(preflight.trade(client, args.domain, chosen, auth_code))
    domain = domains.get_domain(client, args.domain)
    run_change(client, args, domains.trade_domain(domain, chosen, auth_code), None)


def cmd_domains(client: Client, args: argparse.Namespace) -> None:
    rows = domains.list_domains(client, args.pattern)
    if args.json:
        return show_json([d.raw for d in rows])
    for d in rows:
        show_line(
            f"{d.name!s:35} {d.status:5} exp {d.expires}  autorenew={d.autorenew}  "
            f"ns={d.ns_group or ','.join(d.nameservers)}"
        )
    show_line(f"{len(rows)} domains", sys.stderr)


def cmd_domain(client: Client, args: argparse.Namespace) -> None:
    show_object(domains.get_domain_details(client, args.domain), as_json=args.json)


@contextmanager
def dnssec_option() -> Iterator[None]:
    """Name the option that the library knows nothing about."""
    try:
        yield
    except DnssecError as e:
        raise ValueError(f"{e} with --accept-dnssec") from e


def cmd_ns(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    if args.nameservers:
        with dnssec_option():
            change = domains.set_nameservers(
                domain, args.nameservers, accept_dnssec=args.accept_dnssec
            )
        show_other_nameservers(client, domain, change.body or {})
        return run_change(client, args, change, NO_COST)
    nameservers = get_objects(domain.raw, "name_servers")
    if args.json:
        return show_json(nameservers)
    for n in nameservers:
        show_line(describe_nameserver(n))


def describe_nameserver(nameserver: Mapping[str, object]) -> str:
    return " ".join(filter(None, (get_str(nameserver, key) for key in ("name", "ip", "ip6"))))


def show_other_nameservers(
    client: Client, domain: domains.Domain, fields: Mapping[str, object]
) -> None:
    """Before and after, when these fields change the nameservers."""
    old = [get_str(n, "name").lower() for n in get_objects(domain.raw, "name_servers")]
    new = get_objects(fields, "name_servers")
    if "ns_group" in fields:
        show_difference(
            [f"group {domain.ns_group}"] if domain.ns_group else old,
            [f"group {get_str(fields, 'ns_group')}"],
        )
    if not new:
        return
    if any(get_str(n, "ip") or get_str(n, "ip6") for n in new):
        old = [describe_nameserver(n).lower() for n in get_objects(domain.raw, "name_servers")]
    show_difference(old, [describe_nameserver(n) for n in new])
    is_elsewhere = not any(OPENPROVIDER in get_str(n, "name").split(".") for n in new)
    if is_elsewhere and preflight.has_zone(client, str(domain.name)):
        show_line(f"{'':7} the DNS zone in this account stays, but is not used there", sys.stderr)


def cmd_set(client: Client, args: argparse.Namespace) -> None:
    function = api.domains.update_domain
    values: JsonObject = {
        name: operations.parse_value(function, name, text)
        for name, text in operations.split_values(args.fields).items()
    }
    refuse_secrets(values, "use openprovider api domains.update_domain -")
    domain = domains.get_domain(client, args.domain)
    with dnssec_option():
        change = domains.update_domain(domain, values, accept_dnssec=args.accept_dnssec)
    show_other_nameservers(client, domain, values)
    run_change(client, args, change, UNKNOWN_COST)


def cmd_autorenew(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    run_change(client, args, domains.set_autorenew(domain, args.value), NO_COST)


def cmd_privacy(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    if args.value is None:
        if args.json:
            return show_json(
                {
                    "domain": str(domain.name),
                    "enabled": domain.is_private_whois_enabled,
                    "allowed": domain.is_private_whois_allowed,
                }
            )
        state = "on" if domain.is_private_whois_enabled else "off"
        note = "" if domain.is_private_whois_allowed else f"  (not for .{domain.name.extension})"
        show_line(f"{domain.name}: {state}{note}")
        return
    enabled = args.value == "on"
    cost = UNKNOWN_COST if enabled else NO_COST
    run_change(client, args, domains.set_private_whois(domain, enabled), cost)


def cmd_lock(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    run_change(client, args, domains.set_lock(domain, args.value == "on"), NO_COST)


def cmd_renew(client: Client, args: argparse.Namespace) -> None:
    fee = args.accept_premium
    domain = domains.get_domain(client, args.domain)
    require(preflight.renewal(client, args.domain, args.period, accept_premium_fee=fee))
    change = domains.renew_domain(domain, args.period, accept_premium_fee=fee)
    run_change(client, args, change, None)


def cmd_delete(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    show_line(f"{domain.name}: paid until {domain.expires}", sys.stderr)
    change = domains.delete_domain(domain, skip_quarantine=args.skip_quarantine, force=args.force)
    run_change(client, args, change, NO_COST)


def cmd_restore(client: Client, args: argparse.Namespace) -> None:
    fee = args.accept_premium
    domain = domains.get_domain(client, args.domain, deleted=True)
    require(preflight.restoration(client, args.domain, accept_premium_fee=fee))
    change = domains.restore_domain(domain, accept_premium_fee=fee)
    run_change(client, args, change, None)


def cmd_retry(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    auth_code = None if args.auth_code is None else read_auth_code(args.auth_code)
    run_change(client, args, domains.try_again_last_operation(domain, auth_code), UNKNOWN_COST)


def cmd_authcode(client: Client, args: argparse.Namespace) -> None:
    if args.reset:
        domain = domains.get_domain(client, args.domain)
        run_change(client, args, domains.reset_auth_code(domain), NO_COST)
    else:
        show_object(domains.get_auth_code(client, args.domain), as_json=args.json)
