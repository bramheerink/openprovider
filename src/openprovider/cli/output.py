"""What openprovider prints: results on standard output, everything else on standard error."""

import argparse
import json
import sys
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from typing import Final

from .. import preflight
from ..client import Change, Client
from .stdin import ask, is_yes

SECRETS: Final = (
    *("allocation_token", "api_key", "auth_code", "ens_key", "ftld_token", "password"),
    *("password_confirmation", "signature_secret", "trade_auth_key"),
)
HIDDEN: Final = "***"
NO_COST: Final = "none"
UNKNOWN_COST: Final = "unknown, Openprovider may charge for this"
NO_DATE: Final = "0000-00-00 00:00:00"


def show_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def show_object(data: Mapping[str, object], *, as_json: bool) -> None:
    """One thing, as JSON or as a "name: value" line for each field that has a value."""
    if as_json:
        return show_json(data)
    for name, value in _lines(data):
        print(f"{name}: {value}")


def _lines(value: object, name: str = "") -> Iterator[tuple[str, str]]:
    """Nested fields get a dotted name, and lists of objects a number from 1."""
    if value in (None, "", NO_DATE):
        return
    match value:
        case bool():
            yield name, str(value).lower()
        case Mapping():
            for key, item in value.items():
                yield from _lines(item, f"{name}.{key}" if name else str(key))
        case list():
            for number, item in enumerate(value, 1):
                yield from _lines(item, f"{name}.{number}" if isinstance(item, Mapping) else name)
        case _:
            yield name, " ".join(str(value).split())


def _without_secrets(value: object) -> object:
    match value:
        case Mapping():
            return {k: HIDDEN if k in SECRETS else _without_secrets(v) for k, v in value.items()}
        case list():
            return [_without_secrets(item) for item in value]
        case _:
            return value


def confirm(args: argparse.Namespace, change: Change) -> bool:
    path, _, query = change.path.partition("?")
    given = [*urllib.parse.parse_qsl(query, keep_blank_values=True), *(change.params or {}).items()]
    params = [(k, HIDDEN if k in SECRETS else v) for k, v in given]
    shown_query = f"?{urllib.parse.urlencode(params, doseq=True, safe='*')}" if params else ""
    print(f"{change.method} {path}{shown_query}", file=sys.stderr)
    if change.body is not None:
        print(
            json.dumps(_without_secrets(change.body), indent=2, ensure_ascii=False), file=sys.stderr
        )
    if args.dry_run:
        print("(dry run, nothing sent)", file=sys.stderr)
        return False
    if args.yes:
        return True
    if not sys.stdin.isatty():
        raise ValueError("refusing to change without a terminal; pass -y")
    return is_yes(ask("Apply? [y/N] "))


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
        show_object(client.apply(change), as_json=args.json)
