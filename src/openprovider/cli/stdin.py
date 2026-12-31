"""What op reads from standard input."""

import getpass
import sys
from collections.abc import Sequence
from typing import Final

STDIN: Final = "-"


def words(arguments: Sequence[str]) -> list[str]:
    """The arguments, with "-" replaced by the words on standard input."""
    result: list[str] = []
    for argument in arguments:
        result += sys.stdin.read().split() if argument == STDIN else [argument]
    return result


def read_auth_code(value: str | None) -> str:
    """The code itself, or asked for when left out: arguments are visible to other users."""
    if value is None:
        if not sys.stdin.isatty():
            raise ValueError("no auth code: pass --auth-code -, and the code on standard input")
        value = getpass.getpass("Auth code: ")
    elif value == STDIN:
        value = sys.stdin.read()
    return value.strip()
