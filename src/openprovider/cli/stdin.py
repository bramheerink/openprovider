"""What openprovider reads from standard input."""

import getpass
import sys
from collections.abc import Sequence
from typing import Final

STDIN: Final = "-"
YES: Final = ("y", "yes", "j", "ja")


def words(arguments: Sequence[str]) -> list[str]:
    """The arguments, with "-" replaced by the words on standard input."""
    result: list[str] = []
    for argument in arguments:
        result += sys.stdin.read().split() if argument == STDIN else [argument]
    return result


def ask(question: str) -> str:
    """The answer from the terminal; empty at Ctrl-D."""
    print(question, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip()


def is_yes(answer: str) -> bool:
    return answer.lower() in YES


def read_auth_code(value: str | None) -> str:
    """The code itself, or asked for when left out: arguments are visible to other users."""
    if value is None:
        if not sys.stdin.isatty():
            raise ValueError("no auth code: pass --auth-code -, and the code on standard input")
        value = getpass.getpass("Auth code: ")
    elif value == STDIN:
        value = sys.stdin.read()
    return value.strip()
