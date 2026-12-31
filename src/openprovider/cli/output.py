"""What openprovider prints: results on standard output, everything else on standard error."""

import argparse
import codecs
import io
import json
import re
import sys
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from typing import Final, TextIO

from .. import domains, preflight
from ..client import Change, Client
from .stdin import IN_ARGUMENTS, ask, is_yes

SECRETS: Final = (
    *("allocation_token", "api_key", "auth_code", "ens_key", "ftld_token", "password"),
    *("password_confirmation", "signature_secret", "trade_auth_key"),
)
HIDDEN: Final = "***"
NO_COST: Final = "none"
UNKNOWN_COST: Final = "unknown, Openprovider may charge for this"
NO_DATE: Final = "0000-00-00 00:00:00"


# What makes a terminal do something, or shows text in another order than it has.
UNSAFE: Final = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]"
)


def allow_any_encoding() -> None:
    """Write letters that the output cannot have as in \\u00e9, instead of failing on them.

    A change could have been made by then, and would seem to have failed.
    """
    codecs.register_error("openprovider", _escape)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="openprovider")


def _escape(error: UnicodeError) -> tuple[str, int]:
    if not isinstance(error, UnicodeEncodeError):
        raise error
    return json.dumps(error.object[error.start : error.end])[1:-1], error.end


def printable(text: str) -> str:
    """Text that is safe to show: unsafe characters as in \\u001b, which JSON reads back."""
    return UNSAFE.sub(lambda m: f"\\u{ord(m[0]):04x}", text)


def show_line(text: str, file: TextIO | None = None) -> None:
    """One line. Others can choose what is in it, such as the name of a contact."""
    print(printable(text).replace("\n", "\\u000a"), file=file)


def readable(name: object) -> str:
    """To put behind an xn-- name: how people write it. Empty for other names."""
    text = domains.to_unicode(str(name))
    return "" if text == str(name) else f"  ({text})"


def show_json(data: object) -> None:
    print(printable(json.dumps(data, indent=2, ensure_ascii=False)))


def show_object(data: Mapping[str, object], *, as_json: bool) -> None:
    """One thing, as JSON or as a "name: value" line for each field that has a value."""
    if as_json:
        return show_json(data)
    for name, value in _lines(data):
        show_line(f"{name}: {value}")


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


def refuse_secrets(value: object, instead: str) -> None:
    """For what was given as an argument: others can see that, and the shell keeps it."""
    if _without_secrets(value) != value:
        raise ValueError(f"{IN_ARGUMENTS}; {instead}")


def confirm(args: argparse.Namespace, change: Change) -> bool:
    path, _, query = change.path.partition("?")
    given = [*urllib.parse.parse_qsl(query, keep_blank_values=True), *(change.params or {}).items()]
    params = [(k, HIDDEN if k in SECRETS else v) for k, v in given]
    shown_query = f"?{urllib.parse.urlencode(params, doseq=True, safe='*')}" if params else ""
    show_line(f"{change.method} {path}{shown_query}", sys.stderr)
    if change.body is not None:
        body = json.dumps(_without_secrets(change.body), indent=2, ensure_ascii=False)
        print(printable(body), file=sys.stderr)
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
        show_line(f"{'ok' if c.ok else 'FAILED':7} {c.subject}: {c.detail}", sys.stderr)
    failed = [c.subject for c in checks if not c.ok]
    if failed:
        raise ValueError(f"nothing sent, failed: {', '.join(failed)}")


def show_difference(old: Sequence[str], new: Sequence[str]) -> None:
    """What goes away and what comes, in the order given."""
    for sign, these, others in (("-", old, new), ("+", new, old)):
        for text in these:
            if text not in others:
                show_line(f"{'':7} {sign} {text}", sys.stderr)


def run_change(client: Client, args: argparse.Namespace, change: Change, cost: str | None) -> None:
    """Send a change after asking. cost is None when the checks already showed it."""
    if cost:
        print(f"{'':7} cost: {cost}", file=sys.stderr)
    if confirm(args, change):
        show_object(client.apply(change), as_json=args.json)
