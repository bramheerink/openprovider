"""The commands and options of openprovider."""

import argparse
import sys
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Final, NoReturn

from .. import dns
from ..client import TIMEOUT_SECONDS, Client
from ..search import MAX_CHECKS
from . import account, domain, find, login, zone
from .completion import SHELLS, PrintScript
from .help import ARGUMENTS, EXAMPLES, FIRST_USE, LOGIN, WARNINGS
from .stdin import only_stdin

DEFAULT_MAX_TLD_LENGTH: Final = 2
EXIT_USAGE: Final = 2
NAMESERVERS: Final = (
    "at least two, as in ns1.example.net; those in the domain itself need an address: "
    "ns1.example.com=192.0.2.1,2001:db8::1"
)
RECORD_NAME: Final = "www or www.example.com; @ is the zone itself"
RECORD_VALUE: Final = "address, host name or text; quote text with spaces"

type Command = Callable[[Client, argparse.Namespace], None]
type AddCommand = Callable[[str, Command, str], argparse.ArgumentParser]


def positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"not a whole number above 0: {text!r}")
    return value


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

    def add_argument(self, *names: Any, **options: Any) -> argparse.Action:
        """With the usual explanation of an argument, unless it has its own."""
        action = super().add_argument(*names, **options)
        text = action.help or ARGUMENTS[action.dest]
        if options.get("required"):
            text += " (required)"
        action.help = text.replace("%(default)s", str(action.default))
        return action

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        hint = f"{self.epilog}\n" if self.epilog else ""
        self.exit(EXIT_USAGE, f"error: {message}\n\n{hint}More: {self.prog} --help\n")


def build_parser() -> argparse.ArgumentParser:
    # Without abbreviations: "--s" must not quietly mean --skip-quarantine.
    parser = Parser(
        prog="openprovider",
        description="Openprovider command line tool",
        epilog=FIRST_USE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    add_global_options(parser, default=False)
    parser.add_argument("--version", action="version", version=f"%(prog)s {package_version()}")
    parser.add_argument(
        "--completion",
        action=PrintScript,
        choices=SHELLS,
        help="print the script that makes the Tab key complete commands in this shell",
    )
    commands = parser.add_subparsers(metavar="command", required=True)

    def command(name: str, function: Command, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(
            name,
            help=help_text,
            description="\n\n".join(filter(None, (help_text, WARNINGS.get(name)))),
            epilog=f"Example:\n  {EXAMPLES[name]}",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            allow_abbrev=False,
        )
        # SUPPRESS: when absent here, keep the value given before the command.
        add_global_options(sub, default=argparse.SUPPRESS)
        sub.set_defaults(function=function)
        return sub

    add_find_commands(command)
    add_domain_commands(command)
    add_zone_commands(command)
    add_account_commands(command)
    return parser


def add_find_commands(command: AddCommand) -> None:
    p = command("search", find.cmd_search, "find free, short domains and what they cost")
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
        help="highest yearly renewal price (default: no limit)",
    )
    p.add_argument(
        "--max-first-year", type=amount, help="highest price for the first year (default: no limit)"
    )
    p.add_argument("--premium", action="store_true", help="include premium names")
    add_names(p)
    p.add_argument(
        "--limit",
        type=positive,
        metavar="N",
        help="show only the N names with the cheapest renewal; all are checked",
    )
    p.add_argument("--refresh", action="store_true", help="fetch the price list again")
    p.add_argument(
        "--max-checks",
        type=int,
        default=MAX_CHECKS,
        help="refuse searches that check more domains (default: %(default)s)",
    )
    add_timeout(p)
    p.add_argument(
        "--register",
        action="store_true",
        help="ask which free names to register; needs --owner, and the options below apply",
    )
    add_settings(p, is_owner_required=False)
    add_privacy(p)

    p = command("check", find.cmd_check, "availability and registration price")
    p.add_argument("domains", nargs="+", help="domain names; - reads them from stdin")
    add_names(p)
    add_timeout(p)
    p = command("price", find.cmd_price, "first-year and renewal price of a name or an extension")
    p.add_argument(
        "domains",
        nargs="+",
        help="example.li for that exact name, which can be premium; li or .co.uk for the "
        "normal price of an extension; - reads them from stdin",
    )
    p = command("prices", find.cmd_prices, "the live price list of all extensions")
    p.add_argument(
        "--sort", choices=find.PRICE_ORDERS, default="renewal", help="default: %(default)s"
    )
    p.add_argument("--limit", type=positive, metavar="N", help="show only the first N")
    p.add_argument("--max-renew", type=amount, help="highest yearly renewal price")
    p.add_argument("--max-tld-length", type=positive, help="longest extension to show")
    p = command("tld", find.cmd_tld, "extension details and prices")
    p.add_argument("tld")
    p = command("requirements", find.cmd_requirements, "extra data an extension asks for")
    p.add_argument("tld")
    p.add_argument("--operation", default="create", choices=["create", "transfer"])


def add_domain_commands(command: AddCommand) -> None:
    p = command("register", domain.cmd_register, "register a domain")
    p.add_argument("domain")
    p.add_argument("--period", type=int, default=1, help="years")
    add_max_renew(p)
    add_settings(p)
    add_new_domain_options(p)
    p = command(
        "transfer", domain.cmd_transfer, "move a domain from another registrar to this account"
    )
    p.add_argument("domain")
    add_auth_code(p, "asked for when left out; - reads it from stdin")
    add_max_renew(p)
    add_settings(p)
    add_new_domain_options(p)
    p = command("transfer-approve", domain.cmd_transfer_approve, "approve a pending transfer")
    p.add_argument("domain")
    p = command(
        "transfer-email", domain.cmd_transfer_email, "send the confirmation email (FOA1) again"
    )
    p.add_argument("domain")
    p = command("trade", domain.cmd_trade, "change the owner through the registry")
    p.add_argument("domain")
    add_auth_code(p, "when the extension needs one: - asks for it, or reads it from stdin")
    add_settings(p, others="stays as it is")
    add_accept_premium(p)

    p = command("domains", domain.cmd_domains, "list your domains")
    p.add_argument("pattern", nargs="?", help="part of the name, or a pattern with *")
    p = command("domain", domain.cmd_domain, "show one domain in full")
    p.add_argument("domain")
    p = command("ns", domain.cmd_ns, "show or set nameservers")
    p.add_argument("domain")
    p.add_argument("nameservers", nargs="*", help=NAMESERVERS)
    add_accept_dnssec(p)
    p = command(
        "set",
        domain.cmd_set,
        "update domain fields: openprovider set example.com owner_handle=XX123",
    )
    p.add_argument("domain")
    p.add_argument("fields", nargs="+", metavar="field=value")
    add_accept_dnssec(p)
    p = command("autorenew", domain.cmd_autorenew, "set automatic renewal")
    p.add_argument("domain")
    p.add_argument(
        "value", choices=["on", "off", "default"], help="default follows the account setting"
    )
    p = command("privacy", domain.cmd_privacy, "show or set whether WHOIS hides the contacts")
    p.add_argument("domain")
    p.add_argument("value", nargs="?", choices=["on", "off"], help="leave out to only show it")
    p = command("lock", domain.cmd_lock, "set the transfer lock")
    p.add_argument("domain")
    p.add_argument("value", choices=["on", "off"], help="on prevents transfers to others")
    p = command("renew", domain.cmd_renew, "renew a domain")
    p.add_argument("domain")
    p.add_argument("--period", type=int, default=1, help="years")
    add_accept_premium(p)
    p = command("delete", domain.cmd_delete, "give up a domain")
    p.add_argument("domain")
    p.add_argument("--skip-quarantine", action="store_true", help="no chance to restore it")
    p.add_argument("--force", action="store_true", help="even when it has glue records")
    p = command("restore", domain.cmd_restore, "take back a deleted domain; shows what that costs")
    p.add_argument("domain")
    add_accept_premium(p)
    p = command("retry", domain.cmd_retry, "try the last operation again after it failed")
    p.add_argument("domain")
    add_auth_code(p, "for a failed transfer: - asks for it, or reads it from stdin")
    p = command("authcode", domain.cmd_authcode, "show or reset the transfer code")
    p.add_argument("domain")
    p.add_argument("--reset", action="store_true")


def add_zone_commands(command: AddCommand) -> None:
    command("zones", zone.cmd_zones, "list DNS zones")
    p = command("dns", zone.cmd_dns, "list the records of a zone")
    p.add_argument("zone")
    p.add_argument("--type")
    p = command(
        "dns-add",
        zone.cmd_dns_add,
        "add a record: openprovider dns-add example.com A www 192.0.2.1",
    )
    add_record_arguments(p, dns.DEFAULT_TTL, "seconds (default: %(default)s)")
    p.add_argument("value", help=RECORD_VALUE)
    p = command("dns-rm", zone.cmd_dns_rm, "remove records")
    p.add_argument("zone")
    p.add_argument("type")
    p.add_argument("name", help=RECORD_NAME)
    p.add_argument("value", nargs="?", help="only the record with this value")
    p.add_argument("--all", action="store_true", help="remove every match")
    p = command("dns-set", zone.cmd_dns_set, "replace all records of one type at one name")
    add_record_arguments(p, None, f"seconds (default: as it is now, or {dns.DEFAULT_TTL})")
    p.add_argument("values", nargs="+", help=f"{RECORD_VALUE}; one record for each")
    p = command("zone-create", zone.cmd_zone_create, "create a master zone")
    p.add_argument("zone")
    p.add_argument("--template")
    p = command("zone-rm", zone.cmd_zone_rm, "remove a zone with all its records")
    p.add_argument("zone")
    command("nsgroups", zone.cmd_nsgroups, "list nameserver groups")
    p = command("nsgroup-add", zone.cmd_nsgroup_add, "create a nameserver group")
    p.add_argument("name", help="name of the group; openprovider nsgroups lists them")
    p.add_argument("nameservers", nargs="+")
    p = command("nsgroup-set", zone.cmd_nsgroup_set, "replace the nameservers of a group")
    p.add_argument("name", help="name of the group; openprovider nsgroups lists them")
    p.add_argument("nameservers", nargs="+")
    add_accept_dnssec(p)
    p = command("nsgroup-rm", zone.cmd_nsgroup_rm, "remove a nameserver group")
    p.add_argument("name", help="name of the group; openprovider nsgroups lists them")


def add_account_commands(command: AddCommand) -> None:
    command("contacts", account.cmd_contacts, "list contact handles")
    p = command("contact", account.cmd_contact, "show a contact handle")
    p.add_argument("handle")
    p = command("contact-add", account.cmd_contact_add, "add a contact; prints its new handle")
    p.add_argument("--first-name", required=True)
    p.add_argument("--last-name", required=True)
    p.add_argument("--company")
    add_contact_details(p, required=True)
    p = command(
        "contact-set", account.cmd_contact_set, "change a contact, for every domain that uses it"
    )
    p.add_argument("handle")
    add_contact_details(p, required=False)
    p = command("contact-rm", account.cmd_contact_rm, "remove a contact")
    p.add_argument("handle")
    command(
        "verifications", account.cmd_verifications, "email verification status of domain owners"
    )
    p = command("verify-email", account.cmd_verify_email, "send the verification email again")
    p.add_argument("email")
    command("contracts", account.cmd_contracts, "list contracts and whether you signed them")
    command("reseller", account.cmd_reseller, "account details and balance")
    p = command("login", login.cmd_login, "log in; --new sets up your username and password")
    p.description = LOGIN
    p.add_argument("--new", action="store_true", help="ask for a username and password")
    p = command(
        "api",
        account.cmd_api,
        "every operation of the API: openprovider api ssl.list_orders status=ACT",
    )
    p.set_defaults(json=True)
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
    p = command("raw", account.cmd_raw, "any API call: openprovider raw GET domains -p limit=5")
    p.set_defaults(json=True)
    p.add_argument("method")
    p.add_argument("path")
    p.add_argument("-p", "--param", action="append", default=[], help="query parameter k=v")
    p.add_argument("-d", "--data", help="JSON body; - reads it from stdin")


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


def add_names(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--names", action="store_true", help="only the free names, one per line")


def add_timeout(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--timeout",
        type=float,
        default=TIMEOUT_SECONDS,
        metavar="SECONDS",
        help="skip a name when there is no answer after this long (default: %(default)s)",
    )


def add_max_renew(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-renew", type=amount, help="refuse when renewal costs more a year")


def add_new_domain_options(parser: argparse.ArgumentParser) -> None:
    add_privacy(parser)
    add_accept_premium(parser)


def add_privacy(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--privacy", action="store_true", help="hide the contacts from WHOIS")


def add_accept_dnssec(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--accept-dnssec",
        action="store_true",
        help="other nameservers although DNSSEC is on, which can make the domain unreachable",
    )


def add_auth_code(parser: argparse.ArgumentParser, help_text: str) -> None:
    parser.add_argument("--auth-code", type=only_stdin, metavar="-", help=help_text)


def add_accept_premium(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--accept-premium",
        type=amount,
        metavar="AMOUNT",
        help="for a premium name: the exact price you agree to, excluding VAT",
    )


def add_settings(
    parser: argparse.ArgumentParser, others: str = "the owner", *, is_owner_required: bool = True
) -> None:
    parser.set_defaults(privacy=False, accept_premium=None)
    parser.add_argument("--owner", required=is_owner_required, help="contact handle")
    parser.add_argument("--admin", help=f"contact handle (default: {others})")
    parser.add_argument("--tech", help=f"contact handle (default: {others})")
    parser.add_argument("--billing", help=f"contact handle (default: {others})")
    parser.add_argument("--autorenew", choices=["on", "off", "default"])
    parser.add_argument("--ns", nargs="+", action="extend", default=[], help=NAMESERVERS)
    parser.add_argument("--ns-group", help="nameserver group")
    parser.add_argument(
        "--data",
        nargs="+",
        action="extend",
        default=[],
        metavar="name=value",
        help="extra data the extension asks for, see openprovider requirements",
    )


def add_record_arguments(parser: argparse.ArgumentParser, ttl: int | None, ttl_help: str) -> None:
    parser.add_argument("zone")
    parser.add_argument("type")
    parser.add_argument("name", help=RECORD_NAME)
    parser.add_argument("--ttl", type=int, default=ttl, help=ttl_help)
    parser.add_argument("--prio", type=int)
