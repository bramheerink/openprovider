"""Commands for the account and its contacts, and for the API as a whole."""

import argparse
import json
import sys
import urllib.parse
from dataclasses import asdict, fields

from .. import contracts, customers, operations
from .._json import JsonObject, as_object
from ..client import Change, Client
from .completion import CONTACTS, remember
from .output import (
    NO_COST,
    UNKNOWN_COST,
    refuse_secrets,
    run_change,
    show_json,
    show_line,
    show_object,
)
from .stdin import STDIN


def cmd_reseller(client: Client, args: argparse.Namespace) -> None:
    show_object(client.get("resellers", {"with_statistics": True}), as_json=args.json)


def cmd_contracts(client: Client, args: argparse.Namespace) -> None:
    rows = contracts.list_contracts(client)
    if args.json:
        return show_json([asdict(c) for c in rows])
    for c in rows:
        state = f"signed {c.sign_on_date[:10]}" if c.is_signed else "not signed"
        show_line(f"{c.type:30} {state:18} {c.title}")


def cmd_raw(client: Client, args: argparse.Namespace) -> None:
    params: dict[str, list[str]] = {}
    for param in args.param:
        key, separator, value = param.partition("=")
        if not separator:
            raise ValueError(f"expected k=v, got {param!r}")
        params.setdefault(key, []).append(value)
    query = dict(urllib.parse.parse_qsl(args.path.partition("?")[2]))
    refuse_secrets({**query, **params}, "send it in the body, with --data -")
    text = sys.stdin.read() if args.data == STDIN else args.data
    body = as_object(json.loads(text)) if text else None
    if args.data != STDIN:
        refuse_secrets(body, "pass --data -, and the JSON on standard input")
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
            show_line(f"{name:45} {operations.summary(function)}")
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
            refuse_secrets({name: values[name]}, "pass -, and the fields as JSON on standard input")
    result = operations.call(client, function, values)
    if isinstance(result, Change):
        run_change(client, args, result, UNKNOWN_COST)
    else:
        show_json(result)


def cmd_contacts(client: Client, args: argparse.Namespace) -> None:
    rows = customers.list_customers(client)
    remember(client, CONTACTS, {c.handle: c.company or c.name for c in rows})
    if args.json:
        return show_json([c.raw for c in rows])
    for c in rows:
        show_line(f"{c.handle:15} {c.company:30} {c.name:25} {c.email}")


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
    show_line(f"{contact.handle}: {contact.company or contact.name}", sys.stderr)
    run_change(client, args, customers.delete_customer(contact), NO_COST)


def cmd_verifications(client: Client, args: argparse.Namespace) -> None:
    rows = customers.list_domain_email_verifications(client)
    if args.json:
        return show_json([v.raw for v in rows])
    for v in rows:
        show_line(f"{v.domain:35} {v.status:15} {v.email}")


def cmd_verify_email(client: Client, args: argparse.Namespace) -> None:
    run_change(client, args, customers.restart_email_verification(args.email), NO_COST)
