"""What op prints: results on standard output, everything else on standard error."""

import argparse
import json
import sys
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from typing import Final

from .. import preflight
from ..client import Change, Client

SECRETS: Final = ("auth_code",)
NO_COST: Final = "none"
UNKNOWN_COST: Final = "unknown, Openprovider may charge for this"
YES: Final = ("y", "yes", "j", "ja")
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
    match value:
        case None | "" | "0000-00-00 00:00:00":
            return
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
        show_object(client.apply(change), as_json=args.json)
