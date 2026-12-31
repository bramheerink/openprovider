"""What openprovider reads from standard input."""

import argparse
import getpass
import sys
from collections.abc import Sequence
from typing import Final

STDIN: Final = "-"
IN_ARGUMENTS: Final = "a secret in the arguments stays in your shell history"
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


def only_stdin(text: str) -> str:
    """For a secret: refused as an argument, before anything else happens."""
    if text != STDIN:
        raise argparse.ArgumentTypeError(
            f"{IN_ARGUMENTS}; pass - to be asked for it, or to send it on standard input"
        )
    return text


def read_auth_code(value: str | None) -> str:
    """Asked for in a terminal, otherwise read when value is "-"."""
    if sys.stdin.isatty():
        return getpass.getpass("Auth code: ").strip()
    if value is None:
        raise ValueError("no auth code: pass --auth-code -, and the code on standard input")
    return sys.stdin.read().strip()
