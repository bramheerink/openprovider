"""Completion with the Tab key, by the argcomplete package when that is installed."""

import argparse
import os
import sys
from collections.abc import Iterator, Sequence
from typing import Final

from .. import dns, operations

SHELLS: Final = ("bash", "zsh", "fish")
MISSING: Final = (
    "completion needs the argcomplete package: install openprovider[completion], see docs/cli.md"
)
BASH_LISTS: Final = str(ord("?"))  # COMP_TYPE when bash shows the possibilities
DEFAULT_WIDTH: Final = 80


class PrintScript(argparse.Action):
    """Print what a shell needs to complete openprovider commands, and stop."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[object] | None,
        option_string: str | None = None,
    ) -> None:
        try:
            import argcomplete
        except ImportError:
            parser.error(MISSING)
        print(argcomplete.shellcode([parser.prog], use_defaults=False, shell=str(values)))
        parser.exit()


def complete(parser: argparse.ArgumentParser) -> None:
    """Answer the shell and stop, when it asks how to go on. Never runs the command."""
    if "_ARGCOMPLETE" not in os.environ:
        return
    try:
        import argcomplete
    except ImportError:
        sys.exit(1)

    class Finder(argcomplete.CompletionFinder):
        def quote_completions(
            self, completions: list[str], cword_prequote: str, last_wordbreak_pos: int | None
        ) -> list[str]:
            """Bash has no place for an explanation, so it goes behind each possibility."""
            quoted = super().quote_completions(completions, cword_prequote, last_wordbreak_pos)
            is_bash = os.environ.get("_ARGCOMPLETE_SHELL") == "bash"
            if not is_bash or os.environ.get("COMP_TYPE") != BASH_LISTS or len(quoted) < 2:
                return quoted
            help_texts = self.get_display_completions()
            return list(explained({name: help_texts.get(name, "") for name in quoted}))

    for p in _parsers(parser):
        formatter = p._get_formatter()
        for action in p._actions:
            if action.help and action.help != argparse.SUPPRESS:
                action.help = formatter._expand_help(action)
            if action.dest == "type" and not action.choices:
                action.completer = argcomplete.ChoicesCompleter(dns.RECORD_TYPES)  # type: ignore[attr-defined]
            if action.dest == "operation" and not action.choices:
                action.completer = _operations  # type: ignore[attr-defined]
    Finder()(
        parser,
        always_complete_options=False,  # only after a "-"
        default_completer=argcomplete.SuppressCompleter(),  # no file names
    )


def _operations(**_: object) -> dict[str, str]:
    found = operations.all_operations()
    return {name: operations.summary(function) for name, function in found.items()}


def _parsers(parser: argparse.ArgumentParser) -> Iterator[argparse.ArgumentParser]:
    yield parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            yield from action.choices.values()


def explained(help_texts: dict[str, str]) -> Iterator[str]:
    """One line for each, cut to fit the terminal."""
    if len(set(help_texts.values())) == 1:  # about the argument, not about one of its values
        yield from help_texts
        return
    width = _terminal_width()
    column = max(map(len, help_texts)) + 2
    for name, text in help_texts.items():
        line = f"{name:{column}}{' '.join(text.split())}"
        # Bash puts short ones next to each other, which makes them hard to read.
        yield f"{line[: width - 1]:{width // 2 + 1}}" if text else name


def _terminal_width() -> int:
    try:
        with open("/dev/tty") as terminal:  # the standard streams are not the terminal here
            return os.get_terminal_size(terminal.fileno()).columns or DEFAULT_WIDTH
    except OSError:
        return DEFAULT_WIDTH
