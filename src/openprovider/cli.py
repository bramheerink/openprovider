"""op - command line tool for the Openprovider API.

Commands that change something show the request and ask first.
"""

import argparse
import getpass
import json
import logging
import os
import sys
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import asdict, fields
from decimal import Decimal, InvalidOperation
from importlib.metadata import PackageNotFoundError, version
from typing import Final, NoReturn

from . import additional_data, api, contracts, customers, dns, domains, operations, preflight, tlds
from ._json import JsonObject, as_object, get_objects, get_str
from .cli_help import ARGUMENTS, EXAMPLES
from .client import Change, Client
from .errors import OpenproviderError
from .search import MAX_CHECKS, Criteria, search

DEFAULT_MAX_TLD_LENGTH: Final = 2
DEFAULT_MAX_RENEW: Final = Decimal(15)
EXIT_ERROR: Final = 1
EXIT_USAGE: Final = 2
EXIT_INTERRUPTED: Final = 130
EXIT_BROKEN_PIPE: Final = 141  # what a shell reports for SIGPIPE
STDIN: Final = "-"
SECRETS: Final = ("auth_code",)
NO_COST: Final = "none"
UNKNOWN_COST: Final = "unknown, Openprovider may charge for this"
RECORD_NAME: Final = "www or www.example.com; @ is the zone itself"
RECORD_VALUE: Final = "address, host name or text; quote text with spaces"
YES: Final = ("y", "yes", "j", "ja")

type Command = Callable[[Client, argparse.Namespace], None]


def show_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def words(arguments: Sequence[str]) -> list[str]:
    """The arguments, with "-" replaced by the words on standard input."""
    result: list[str] = []
    for argument in arguments:
        result += sys.stdin.read().split() if argument == STDIN else [argument]
    return result


def confirm(args: argparse.Namespace, change: Change) -> bool:
    query = f"?{urllib.parse.urlencode(change.params, doseq=True)}" if change.params else ""
    print(f"{change.method} {change.path}{query}", file=sys.stderr)
    if change.body is not None:
        shown = {k: "***" if k in SECRETS else v for k, v in change.body.items()}
        print(json.dumps(shown, indent=2, ensure_ascii=False), file=sys.stderr)
    if args.dry_run:
        print("(dry run, nothing sent)", file=sys.stderr)
        return False
    if args.yes:
        return True
    if not sys.stdin.isatty():
        raise ValueError("refusing to change without a terminal; pass -y")
    print("Apply? [y/N] ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip().lower() in YES  # empty at Ctrl-D: no


def require(checks: Sequence[preflight.Check]) -> None:
    """Show the checks, and stop when one failed."""
    for c in checks:
        print(f"{'ok' if c.ok else 'FAILED':7} {c.subject}: {c.detail}", file=sys.stderr)
    failed = [c.subject for c in checks if not c.ok]
    if failed:
        raise ValueError(f"nothing sent, failed: {', '.join(failed)}")


def run_change(client: Client, args: argparse.Namespace, change: Change, cost: str | None) -> None:
    """Send a change after asking. cost is None when the checks already showed it."""
    if cost:
        print(f"{'':7} cost: {cost}", file=sys.stderr)
    if confirm(args, change):
        show_json(client.apply(change))


# ---------------------------------------------------------------- account


def cmd_login(client: Client, args: argparse.Namespace) -> None:
    client.login()
    print("ok, token cached in", client.config.cache_dir)


def cmd_reseller(client: Client, args: argparse.Namespace) -> None:
    show_json(client.get("resellers", {"with_statistics": True}))


def cmd_contracts(client: Client, args: argparse.Namespace) -> None:
    rows = contracts.list_contracts(client)
    if args.json:
        return show_json([asdict(c) for c in rows])
    for c in rows:
        state = f"signed {c.sign_on_date[:10]}" if c.is_signed else "not signed"
        print(f"{c.type:30} {state:18} {c.title}")


def cmd_raw(client: Client, args: argparse.Namespace) -> None:
    params: dict[str, list[str]] = {}
    for param in args.param:
        key, separator, value = param.partition("=")
        if not separator:
            raise ValueError(f"expected k=v, got {param!r}")
        params.setdefault(key, []).append(value)
    body = as_object(json.loads(args.data)) if args.data else None
    method = args.method.upper()
    if method == "GET":
        show_json(client.request(method, args.path, params, body))
        return
    path = args.path
    if params:
        path += ("&" if "?" in path else "?") + urllib.parse.urlencode(params, doseq=True)
    run_change(client, args, Change(method, path, body), UNKNOWN_COST)


def cmd_api(client: Client, args: argparse.Namespace) -> None:
    available = operations.all_operations()
    function = available.get(args.operation)
    if function is None:
        found = {n: f for n, f in available.items() if n.startswith(args.operation)}
        if not found or args.values:
            raise ValueError(f"no operation {args.operation!r}; op api lists them")
        for name, function in found.items():
            print(f"{name:45} {operations.summary(function)}")
        return
    if args.describe:
        print(operations.describe(args.operation, function))
        return
    if args.template:
        return show_json(operations.template(function))
    values: JsonObject = {}
    for value in args.values:
        if value == STDIN:
            values |= as_object(json.load(sys.stdin))
        else:
            name, text = operations.split_value(value)
            if name in values:
                raise ValueError(f"{name} is given twice")
            values[name] = operations.parse_value(function, name, text)
    result = operations.call(client, function, values)
    if isinstance(result, Change):
        run_change(client, args, result, UNKNOWN_COST)
    else:
        show_json(result)


def cmd_contacts(client: Client, args: argparse.Namespace) -> None:
    rows = customers.list_customers(client)
    if args.json:
        return show_json([c.raw for c in rows])
    for c in rows:
        print(f"{c.handle:15} {c.company:30} {c.name:25} {c.email}")


def cmd_contact(client: Client, args: argparse.Namespace) -> None:
    show_json(customers.get_customer(client, args.handle).raw)


def details(args: argparse.Namespace) -> customers.Details:
    return customers.Details(**{f.name: getattr(args, f.name) for f in fields(customers.Details)})


def cmd_contact_add(client: Client, args: argparse.Namespace) -> None:
    change = customers.create_customer(args.first_name, args.last_name, details(args), args.company)
    run_change(client, args, change, NO_COST)


def cmd_contact_set(client: Client, args: argparse.Namespace) -> None:
    changed = details(args)
    if changed == customers.Details():
        raise ValueError("nothing to change; see op contact-set --help")
    run_change(
        client,
        args,
        customers.update_customer(customers.get_customer(client, args.handle), changed),
        NO_COST,
    )


def cmd_contact_rm(client: Client, args: argparse.Namespace) -> None:
    contact = customers.get_customer(client, args.handle)
    print(f"{contact.handle}: {contact.company or contact.name}", file=sys.stderr)
    run_change(client, args, customers.delete_customer(contact), NO_COST)


def cmd_verifications(client: Client, args: argparse.Namespace) -> None:
    rows = customers.list_domain_email_verifications(client)
    if args.json:
        return show_json(rows)
    for r in rows:
        print(f"{get_str(r, 'domain'):35} {get_str(r, 'status'):15} {get_str(r, 'email')}")


def cmd_verify_email(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, customers.restart_email_verification(args.email), NO_COST)


# ---------------------------------------------------------------- domains


def cmd_domains(client: Client, args: argparse.Namespace) -> None:
    rows = domains.list_domains(client, args.pattern)
    if args.json:
        return show_json([d.raw for d in rows])
    for d in rows:
        print(
            f"{d.name!s:35} {d.status:5} exp {d.expires}  autorenew={d.autorenew}  "
            f"ns={d.ns_group or ','.join(d.nameservers)}"
        )
    print(f"{len(rows)} domains", file=sys.stderr)


def cmd_domain(client: Client, args: argparse.Namespace) -> None:
    show_json(domains.get_domain_details(client, args.domain))


def cmd_ns(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    if args.nameservers:
        return run_change(client, args, domains.set_nameservers(domain, args.nameservers), NO_COST)
    nameservers = get_objects(domain.raw, "name_servers")
    if args.json:
        return show_json(nameservers)
    for n in nameservers:
        print(get_str(n, "name"), get_str(n, "ip"), get_str(n, "ip6"))


def cmd_set(client: Client, args: argparse.Namespace) -> None:
    function = api.domains.update_domain
    values: JsonObject = {
        name: operations.parse_value(function, name, text)
        for name, text in operations.split_values(args.fields).items()
    }
    run_change(
        client,
        args,
        domains.update_domain(domains.get_domain(client, args.domain), values),
        UNKNOWN_COST,
    )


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
        print(f"{domain.name}: {state}{note}")
        return
    enabled = args.value == "on"
    cost = UNKNOWN_COST if enabled else NO_COST
    run_change(client, args, domains.set_private_whois(domain, enabled), cost)


def cmd_lock(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    run_change(client, args, domains.set_lock(domain, args.value == "on"), NO_COST)


def cmd_renew(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    require(preflight.renewal(client, args.domain, args.period))
    run_change(client, args, domains.renew_domain(domain, args.period), None)


def cmd_delete(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    print(f"{domain.name}: paid until {domain.expires}", file=sys.stderr)
    change = domains.delete_domain(domain, skip_quarantine=args.skip_quarantine, force=args.force)
    run_change(client, args, change, NO_COST)


def cmd_restore(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain, deleted=True)
    require(preflight.restoration(client, args.domain))
    run_change(client, args, domains.restore_domain(domain), None)


def cmd_retry(client: Client, args: argparse.Namespace) -> None:
    domain = domains.get_domain(client, args.domain)
    auth_code = None if args.auth_code is None else read_auth_code(args.auth_code)
    run_change(client, args, domains.try_again_last_operation(domain, auth_code), UNKNOWN_COST)


def cmd_authcode(client: Client, args: argparse.Namespace) -> None:
    if args.reset:
        domain = domains.get_domain(client, args.domain)
        run_change(client, args, domains.reset_auth_code(domain), NO_COST)
    else:
        show_json(domains.get_auth_code(client, args.domain))


def cmd_check(client: Client, args: argparse.Namespace) -> None:
    wanted = [domains.parse_domain(d) for d in words(args.domains)]
    rows = domains.check_domain(client, wanted)
    unanswered = set(wanted) - {a.name for a in rows}
    for name in sorted(unanswered, key=str):
        print(f"no answer about {name}", file=sys.stderr)
    if args.json:
        return show_json(
            [
                {
                    "domain": str(a.name),
                    "status": a.status,
                    "price": str(a.price.amount) if a.price else None,
                    "currency": a.price.currency if a.price else None,
                    "is_premium": a.is_premium,
                    "reason": a.reason,
                }
                for a in rows
            ]
        )
    for a in rows:
        premium = "premium " if a.is_premium else ""
        print(f"{a.name!s:35} {a.status:10} {a.price or ''!s:>12}  {premium}{a.reason}")


def cmd_search(client: Client, args: argparse.Namespace) -> None:
    criteria = Criteria(
        tlds=tuple(t.lstrip(".").lower() for t in args.tld),
        max_tld_length=None if args.tld else args.max_tld_length,
        max_renew=args.max_renew,
        max_first_year=args.max_first_year,
        include_premium=args.premium,
    )
    offers = search(client, words(args.patterns), criteria, args.max_checks, refresh=args.refresh)
    if args.json:
        return show_json(
            [
                {
                    "domain": str(o.name),
                    "first_year": str(o.first_year.amount),
                    "renew": str(o.renew.amount) if o.renew else None,
                    "currency": o.first_year.currency,
                    "min_years": o.tld.min_years,
                    "is_premium": o.is_premium,
                    "restrictions": o.tld.restrictions,
                }
                for o in offers
            ]
        )
    if offers:
        print(f"{'DOMAIN':25} {'RENEWAL/YR':>14} {'FIRST YEAR':>14}")
    for o in offers:
        notes = ["premium"] if o.is_premium else []
        if o.tld.min_years > 1:
            notes.append(f"min. {o.tld.min_years} years")
        renewal = o.renew or "unknown"
        print(f"{o.name!s:25} {renewal!s:>14} {o.first_year!s:>14}  {', '.join(notes)}".rstrip())
    restricted = {o.tld.name: o.tld.restrictions for o in offers if o.tld.restrictions}
    if restricted:
        print("\nConditions:")
    for name, restrictions in restricted.items():
        print(f"  .{name}: {' '.join(restrictions)}")
    print(f"{len(offers)} free, prices excluding VAT", file=sys.stderr)


def describe_quote(domain: str, quote: domains.Quote) -> str:
    premium = "  (premium)" if quote.is_premium else ""
    return f"{domain}: renewal {quote.renew} a year, first year {quote.register}{premium}"


def cmd_price(client: Client, args: argparse.Namespace) -> None:
    quotes = {d: domains.get_quote(client, d) for d in words(args.domains)}
    if args.json:
        return show_json(
            [
                {
                    "domain": domain,
                    "renew": str(q.renew.amount),
                    "first_year": str(q.register.amount),
                    "currency": q.renew.currency,
                    "is_premium": q.is_premium,
                }
                for domain, q in quotes.items()
            ]
        )
    for domain, quote in quotes.items():
        print(describe_quote(domain, quote))


def show_requirements(title: str, found: Sequence[additional_data.Specification]) -> None:
    print(f"{title}:" if found else f"{title}: nothing extra")
    for r in found:
        note = "required" if r.required else "optional"
        print(f"  {r.name} ({note}) {r.description}".rstrip())
        for value, meaning in r.options.items():
            print(f"    {value}" + (f": {meaning}" if meaning != value else ""))


def cmd_requirements(client: Client, args: argparse.Namespace) -> None:
    for_domain = additional_data.get_additional_data(client, args.tld, args.operation)
    for_owner = additional_data.get_customer_additional_data(client, args.tld)
    if args.json:
        return show_json(
            {
                "domain": [asdict(r) for r in for_domain],
                "owner": [asdict(r) for r in for_owner],
            }
        )
    show_requirements("With the domain (--data)", for_domain)
    show_requirements("On the owner's contact handle", for_owner)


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


def read_auth_code(value: str | None) -> str:
    """The code itself, or asked for when left out: arguments are visible to other users."""
    if value is None:
        if not sys.stdin.isatty():
            raise ValueError("no auth code: pass --auth-code -, and the code on standard input")
        value = getpass.getpass("Auth code: ")
    elif value == STDIN:
        value = sys.stdin.read()
    return value.strip()


def cmd_register(client: Client, args: argparse.Namespace) -> None:
    chosen = settings(args)
    require(
        preflight.registration(
            client, args.domain, chosen, years=args.period, max_renew=args.max_renew
        )
    )
    run_change(client, args, domains.create_domain(args.domain, chosen, args.period), None)


def cmd_transfer(client: Client, args: argparse.Namespace) -> None:
    chosen = settings(args)
    require(preflight.transfer(client, args.domain, chosen, max_renew=args.max_renew))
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
    require(preflight.trade(client, args.domain, chosen))
    auth_code = None if args.auth_code is None else read_auth_code(args.auth_code)
    run_change(client, args, domains.trade_domain(args.domain, chosen, auth_code), None)


def cmd_tld(client: Client, args: argparse.Namespace) -> None:
    show_json(tlds.get_tld(client, args.tld))


# ---------------------------------------------------------------- dns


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


def cmd_zone_rm(client: Client, args: argparse.Namespace) -> None:
    count = len(dns.list_zone_records(client, args.zone))
    print(f"{dns.zone_name(args.zone)}: {count} records will be lost", file=sys.stderr)
    run_change(client, args, dns.delete_zone(args.zone), NO_COST)


# ---------------------------------------------------------------- arguments


def amount(text: str) -> Decimal:
    """A price; accepts a decimal comma."""
    try:
        value = Decimal(text.replace(",", "."))
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"not an amount: {text!r}") from None
    if not value.is_finite() or value < 0:
        raise argparse.ArgumentTypeError(f"not an amount: {text!r}")
    return value


def package_version() -> str:
    try:
        return version("openprovider")
    except PackageNotFoundError:
        return "(not installed)"


def add_global_options(parser: argparse.ArgumentParser, default: object) -> None:
    """Options that work both before and after the command."""

    def flag(*names: str, help_text: str) -> None:
        parser.add_argument(*names, action="store_true", default=default, help=help_text)

    flag("-y", "--yes", help_text="apply changes without asking")
    flag(
        "-n",
        "--dry-run",
        help_text="check whether it would work, but send nothing",
    )
    flag("--json", help_text="JSON output")


class Parser(argparse.ArgumentParser):
    """Shows the example when the arguments are wrong, not only what is missing."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        hint = f"{self.epilog}\n" if self.epilog else ""
        self.exit(EXIT_USAGE, f"error: {message}\n\n{hint}More: {self.prog} --help\n")


def build_parser() -> argparse.ArgumentParser:
    # Without abbreviations: "--s" must not quietly mean --skip-quarantine.
    parser = Parser(prog="op", description="Openprovider command line tool", allow_abbrev=False)
    add_global_options(parser, default=False)
    parser.add_argument("--version", action="version", version=f"%(prog)s {package_version()}")
    commands = parser.add_subparsers(metavar="command", required=True)

    def command(name: str, function: Command, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(
            name,
            help=help_text,
            description=help_text,
            epilog=f"Example:\n  {EXAMPLES[name]}",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            allow_abbrev=False,
        )
        # SUPPRESS: when absent here, keep the value given before the command.
        add_global_options(sub, default=argparse.SUPPRESS)
        sub.set_defaults(function=function)
        return sub

    p = command("search", cmd_search, "find free, short domains that stay cheap")
    p.add_argument(
        "patterns",
        nargs="+",
        metavar="pattern",
        help="name without extension; ? is a letter, # a digit, * either (quote it); - reads stdin",
    )
    p.add_argument(
        "--tld", nargs="+", action="extend", default=[], help="only these extensions, of any length"
    )
    p.add_argument(
        "--max-tld-length",
        type=int,
        default=DEFAULT_MAX_TLD_LENGTH,
        help="longest extension to consider (default: %(default)s)",
    )
    p.add_argument(
        "--max-renew",
        type=amount,
        default=DEFAULT_MAX_RENEW,
        help="highest yearly renewal price (default: %(default)s)",
    )
    p.add_argument("--max-first-year", type=amount, help="highest price for the first year")
    p.add_argument("--premium", action="store_true", help="include premium names")
    p.add_argument("--refresh", action="store_true", help="fetch the price list again")
    p.add_argument(
        "--max-checks",
        type=int,
        default=MAX_CHECKS,
        help="refuse searches that check more domains (default: %(default)s)",
    )

    p = command("check", cmd_check, "availability and registration price")
    p.add_argument("domains", nargs="+", help="domain names; - reads them from stdin")
    p = command("price", cmd_price, "live first-year and renewal price of exact names")
    p.add_argument("domains", nargs="+", help="domain names; - reads them from stdin")
    p = command("tld", cmd_tld, "extension details and prices")
    p.add_argument("tld")
    p = command("requirements", cmd_requirements, "extra data an extension asks for")
    p.add_argument("tld")
    p.add_argument("--operation", default="create", choices=["create", "transfer"])
    p = command("register", cmd_register, "register a domain")
    p.add_argument("domain")
    p.add_argument("--period", type=int, default=1, help="years")
    add_max_renew(p)
    add_settings(p)
    add_accept_premium(p)
    p = command("transfer", cmd_transfer, "move a domain from another registrar to this account")
    p.add_argument("domain")
    p.add_argument("--auth-code", help="asked for when left out; - reads it from stdin")
    add_max_renew(p)
    add_settings(p)
    add_accept_premium(p)
    p = command("transfer-approve", cmd_transfer_approve, "approve a pending transfer")
    p.add_argument("domain")
    p = command("transfer-email", cmd_transfer_email, "send the confirmation email (FOA1) again")
    p.add_argument("domain")
    p = command("trade", cmd_trade, "change the owner through the registry")
    p.add_argument("domain")
    p.add_argument("--auth-code", help="when the extension needs one; - reads it from stdin")
    add_settings(p)

    p = command("domains", cmd_domains, "list your domains")
    p.add_argument("pattern", nargs="?", help="part of the name, or a pattern with *")
    p = command("domain", cmd_domain, "show one domain in full")
    p.add_argument("domain")
    p = command("ns", cmd_ns, "show or set nameservers")
    p.add_argument("domain")
    p.add_argument("nameservers", nargs="*")
    p = command("set", cmd_set, "update domain fields: op set example.com owner_handle=XX123")
    p.add_argument("domain")
    p.add_argument("fields", nargs="+", metavar="field=value")
    p = command("autorenew", cmd_autorenew, "set automatic renewal")
    p.add_argument("domain")
    p.add_argument(
        "value", choices=["on", "off", "default"], help="default follows the account setting"
    )
    p = command("privacy", cmd_privacy, "show or set whether WHOIS hides the contacts")
    p.add_argument("domain")
    p.add_argument("value", nargs="?", choices=["on", "off"], help="leave out to only show it")
    p = command("lock", cmd_lock, "set the transfer lock")
    p.add_argument("domain")
    p.add_argument("value", choices=["on", "off"], help="on prevents transfers to others")
    p = command("renew", cmd_renew, "renew a domain")
    p.add_argument("domain")
    p.add_argument("--period", type=int, default=1, help="years")
    p = command("delete", cmd_delete, "give up a domain")
    p.add_argument("domain")
    p.add_argument("--skip-quarantine", action="store_true", help="no chance to restore it")
    p.add_argument("--force", action="store_true", help="even when it has glue records")
    p = command("restore", cmd_restore, "take back a deleted domain; shows what that costs")
    p.add_argument("domain")
    p = command("retry", cmd_retry, "try the last operation again after it failed")
    p.add_argument("domain")
    p.add_argument("--auth-code", help="for a failed transfer; - reads it from stdin")
    p = command("authcode", cmd_authcode, "show or reset the transfer code")
    p.add_argument("domain")
    p.add_argument("--reset", action="store_true")

    command("zones", cmd_zones, "list DNS zones")
    p = command("dns", cmd_dns, "list the records of a zone")
    p.add_argument("zone")
    p.add_argument("--type")
    p = command("dns-add", cmd_dns_add, "add a record: op dns-add example.com A www 192.0.2.1")
    add_record_arguments(p)
    p.add_argument("value", help=RECORD_VALUE)
    p = command("dns-rm", cmd_dns_rm, "remove records")
    p.add_argument("zone")
    p.add_argument("type")
    p.add_argument("name", help=RECORD_NAME)
    p.add_argument("value", nargs="?", help="only the record with this value")
    p.add_argument("--all", action="store_true", help="remove every match")
    p = command("dns-set", cmd_dns_set, "replace all records of one type at one name")
    add_record_arguments(p)
    p.add_argument("values", nargs="+", help=f"{RECORD_VALUE}; one record for each")
    p = command("zone-create", cmd_zone_create, "create a master zone")
    p.add_argument("zone")
    p.add_argument("--template")
    p = command("zone-rm", cmd_zone_rm, "remove a zone with all its records")
    p.add_argument("zone")
    command("nsgroups", cmd_nsgroups, "list nameserver groups")
    p = command("nsgroup-add", cmd_nsgroup_add, "create a nameserver group")
    p.add_argument("name", help="name of the group; op nsgroups lists them")
    p.add_argument("nameservers", nargs="+")
    p = command("nsgroup-set", cmd_nsgroup_set, "replace the nameservers of a group")
    p.add_argument("name", help="name of the group; op nsgroups lists them")
    p.add_argument("nameservers", nargs="+")
    p = command("nsgroup-rm", cmd_nsgroup_rm, "remove a nameserver group")
    p.add_argument("name", help="name of the group; op nsgroups lists them")

    command("contacts", cmd_contacts, "list contact handles")
    p = command("contact", cmd_contact, "show a contact handle")
    p.add_argument("handle")
    p = command("contact-add", cmd_contact_add, "add a contact; prints its new handle")
    p.add_argument("--first-name", required=True)
    p.add_argument("--last-name", required=True)
    p.add_argument("--company")
    add_contact_details(p, required=True)
    p = command("contact-set", cmd_contact_set, "change a contact, for every domain that uses it")
    p.add_argument("handle")
    add_contact_details(p, required=False)
    p = command("contact-rm", cmd_contact_rm, "remove a contact")
    p.add_argument("handle")
    command("verifications", cmd_verifications, "email verification status of domain owners")
    p = command("verify-email", cmd_verify_email, "send the verification email again")
    p.add_argument("email")
    command("contracts", cmd_contracts, "list contracts and whether you signed them")
    command("reseller", cmd_reseller, "account details and balance")
    command("login", cmd_login, "log in and cache the token")
    p = command("api", cmd_api, "every operation of the API: op api ssl.list_orders status=ACT")
    p.add_argument("operation", nargs="?", default="", help="section.name; a part lists matches")
    p.add_argument(
        "values",
        nargs="*",
        metavar="name=value",
        help="fields of the operation, nested ones as JSON; - reads a JSON object from stdin",
    )
    p.add_argument("--describe", action="store_true", help="show the fields of the operation")
    p.add_argument(
        "--template",
        action="store_true",
        help="print all fields as JSON to fill in, remove from, and pass back with -",
    )
    p = command("raw", cmd_raw, "any API call: op raw GET domains -p limit=5")
    p.add_argument("method")
    p.add_argument("path")
    p.add_argument("-p", "--param", action="append", default=[], help="query parameter k=v")
    p.add_argument("-d", "--data", help="JSON body")

    for sub in commands.choices.values():
        for argument in sub._actions:
            argument.help = argument.help or ARGUMENTS[argument.dest]
    return parser


def add_contact_details(parser: argparse.ArgumentParser, required: bool) -> None:
    parser.add_argument("--email", required=required)
    parser.add_argument("--phone", required=required, help='as in "+31 20 1234567"')
    parser.add_argument("--street", required=required)
    parser.add_argument("--number", required=required, help="house number")
    parser.add_argument("--suffix", help="unit or addition to the house number")
    parser.add_argument("--zipcode", required=required)
    parser.add_argument("--city", required=required)
    parser.add_argument("--state")
    parser.add_argument("--country", required=required, help="two-letter code")
    parser.add_argument("--vat", help="VAT number")
    parser.add_argument("--registration-number", help="number in the company register")
    parser.add_argument("--comments")


def add_max_renew(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-renew", type=amount, help="refuse when renewal costs more a year")


def add_accept_premium(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--accept-premium",
        type=amount,
        metavar="AMOUNT",
        help="for a premium name: the exact price you agree to, excluding VAT",
    )


def add_settings(parser: argparse.ArgumentParser) -> None:
    parser.set_defaults(accept_premium=None)
    parser.add_argument("--owner", required=True, help="contact handle")
    parser.add_argument("--admin", help="contact handle (default: the owner)")
    parser.add_argument("--tech", help="contact handle (default: the owner)")
    parser.add_argument("--billing", help="contact handle (default: the owner)")
    parser.add_argument("--autorenew", default="default", choices=["on", "off", "default"])
    parser.add_argument("--privacy", action="store_true", help="hide the contacts from WHOIS")
    parser.add_argument("--ns", nargs="+", action="extend", default=[], help="nameservers")
    parser.add_argument("--ns-group", help="nameserver group")
    parser.add_argument(
        "--data",
        nargs="+",
        action="extend",
        default=[],
        metavar="name=value",
        help="extra data the extension asks for, see op requirements",
    )


def add_record_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("zone")
    parser.add_argument("type")
    parser.add_argument("name", help=RECORD_NAME)
    parser.add_argument("--ttl", type=int, default=dns.DEFAULT_TTL)
    parser.add_argument("--prio", type=int)


def main(argv: Sequence[str] | None = None) -> None:
    logging.basicConfig(format="%(levelname)s %(message)s")
    args = build_parser().parse_args(argv)
    try:
        args.function(Client(), args)
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader stopped early, as in "op domains | head". Python would fail
        # again when it flushes standard output at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(EXIT_BROKEN_PIPE)
    except (OpenproviderError, ValueError) as e:
        print("error:", e, file=sys.stderr)
        sys.exit(EXIT_ERROR)
    except KeyboardInterrupt:
        sys.exit(EXIT_INTERRUPTED)
