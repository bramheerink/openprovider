"""Commands for the account and its contacts, and for the API as a whole."""

import argparse
import json
import sys
import urllib.parse
from dataclasses import asdict, fields

from .. import contracts, customers, operations
from .._json import JsonObject, as_object, get_str
from ..client import Change, Client
from .output import NO_COST, UNKNOWN_COST, run_change, show_json, show_object
from .stdin import STDIN


def cmd_reseller(client: Client, args: argparse.Namespace) -> None:
    show_object(client.get("resellers", {"with_statistics": True}), as_json=args.json)


def cmd_contracts(client: Client, args: argparse.Namespace) -> None:
    rows = contracts.list_contracts(client)
    if args.json:
        return show_json([asdict(c) for c in rows])
    for c in rows:
        state = f"signed {c.sign_on_date[:10]}" if c.is_signed else "not signed"
        print(f"{c.type:30} {state:18} {c.title}")


def _refuse(constant: str) -> object:
    """Python reads and writes NaN and Infinity, but they are not JSON."""
    raise ValueError(f"not a JSON value: {constant}")


def cmd_raw(client: Client, args: argparse.Namespace) -> None:
    params: dict[str, list[str]] = {}
    for param in args.param:
        key, separator, value = param.partition("=")
        if not separator:
            raise ValueError(f"expected k=v, got {param!r}")
        params.setdefault(key, []).append(value)
    body = as_object(json.loads(args.data, parse_constant=_refuse)) if args.data else None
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
            raise ValueError(f"no operation {args.operation!r}; openprovider api lists them")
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
    show_object(customers.get_customer(client, args.handle).raw, as_json=args.json)


def details(args: argparse.Namespace) -> customers.Details:
    return customers.Details(**{f.name: getattr(args, f.name) for f in fields(customers.Details)})


def cmd_contact_add(client: Client, args: argparse.Namespace) -> None:
    change = customers.create_customer(args.first_name, args.last_name, details(args), args.company)
    run_change(client, args, change, NO_COST)


def cmd_contact_set(client: Client, args: argparse.Namespace) -> None:
    changed = details(args)
    if changed == customers.Details():
        raise ValueError("nothing to change; see openprovider contact-set --help")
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
