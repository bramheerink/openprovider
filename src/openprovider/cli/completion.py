"""Completion with the Tab key, by the argcomplete package when that is installed."""

import argparse
import math
import os
import sys
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Final

from .. import api, dns, operations, tlds
from ..client import Client
from ..config import load_config
from ..errors import ConfigError

SHELLS: Final = ("bash", "zsh", "fish")
MISSING: Final = (
    "completion needs the argcomplete package: install openprovider[completion], see docs/cli.md"
)
BASH_LISTS: Final = str(ord("?"))  # COMP_TYPE when bash shows the possibilities
DEFAULT_WIDTH: Final = 80
METHODS: Final = ("GET", "POST", "PUT", "DELETE")
NEW_DOMAIN: Final = ("register", "transfer")  # commands for a domain that is not yours yet
# What is remembered for the Tab key; the names of files in the cache.
DOMAINS: Final = "domains"
ZONES: Final = "zones"
CONTACTS: Final = "contacts"
GROUPS: Final = "nsgroups"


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

    is_bash = os.environ.get("_ARGCOMPLETE_SHELL") == "bash"
    is_list = os.environ.get("COMP_TYPE") == BASH_LISTS
    word = os.environ.get("COMP_LINE", "").rpartition(" ")[2]
    unknown: list[argparse.Action] = []  # wants a value, and there is none to suggest

    class Values(argcomplete.completers.BaseCompleter):
        def __call__(
            self, *, prefix: str, action: argparse.Action, **context: Any
        ) -> dict[str, str]:
            found = suggestions(action, **context)
            if not any(name.startswith(prefix) for name in found):
                unknown.append(action)
            return found

    class Finder(argcomplete.CompletionFinder):
        def filter_completions(self, completions: list[str]) -> list[str]:
            """Options only when asked for, or when nothing else has to be typed first."""
            found = super().filter_completions(completions)
            if word.startswith("-"):
                return found
            if values := [c for c in found if not c.startswith("-")]:
                return values
            return [] if any(a.nargs not in ("?", "*") for a in unknown) else found

        def quote_completions(
            self, completions: list[str], cword_prequote: str, last_wordbreak_pos: int | None
        ) -> list[str]:
            """Bash has no place for an explanation, so it goes behind each possibility."""
            quoted = super().quote_completions(completions, cword_prequote, last_wordbreak_pos)
            if not is_bash:
                return quoted
            texts = self.get_display_completions()
            shown = {name: texts.get(name, "") for name in quoted}
            if not word and unknown and all(name.startswith("-") for name in quoted):
                # Bash only lists when there are several, and types what they all start with.
                hint = {f"<{unknown[0].dest}>": unknown[0].help or "", " ": ""}
                return list(explained(hint | shown))
            return list(explained(shown)) if is_list and len(quoted) > 1 else quoted

    Finder()(parser, always_complete_options="long", default_completer=Values())


def suggestions(
    action: argparse.Action, parser: argparse.ArgumentParser, parsed_args: argparse.Namespace
) -> dict[str, str]:
    """Values for an argument and what they are, without asking Openprovider."""
    command = parser.prog.rpartition(" ")[2]
    match action.dest:
        case "domain" if command not in NEW_DOMAIN:
            return remembered(DOMAINS)
        case "zone":
            return remembered(DOMAINS if command == "zone-create" else ZONES)
        case "owner" | "admin" | "tech" | "billing" | "handle":
            return remembered(CONTACTS)
        case "ns_group":
            return remembered(GROUPS)
        case "name" if command in ("nsgroup-set", "nsgroup-rm"):
            return remembered(GROUPS)
        case "tld":
            client = _offline_client()
            return dict.fromkeys(tlds.cached_names(client) if client else [], "")
        case "type":
            return dict.fromkeys(dns.RECORD_TYPES, "")
        case "method":
            return dict.fromkeys(METHODS, "")
        case "operation":
            found = operations.all_operations()
            return {name: operations.summary(function) for name, function in found.items()}
        case "fields":
            return _fields(api.domains.update_domain, parsed_args.fields, {"id"})
        case "values" if function := operations.all_operations().get(
            getattr(parsed_args, "operation", "")
        ):
            return _fields(function, parsed_args.values, set())
    return {}


def _fields(
    function: operations.Operation, given: Sequence[str] | None, skipped: set[str]
) -> dict[str, str]:
    """As in "status=", without those that are there already."""
    skipped = skipped | {text.partition("=")[0] for text in given or ()}
    return {
        f"{name}=": "required" if parameter.default is parameter.empty else "optional"
        for name, parameter in operations.fields(function).items()
        if name not in skipped
    }


def remember(client: Client, kind: str, names: Mapping[str, str]) -> None:
    """Keep the names that a command listed, and what they are, for the Tab key."""
    client.write_cache(f"{kind}.json", dict(names))


def remembered(kind: str) -> dict[str, str]:
    client = _offline_client()
    names = client.read_cache(f"{kind}.json", math.inf) if client else None
    return {str(k): str(v) for k, v in names.items()} if isinstance(names, dict) else {}


def _offline_client() -> Client | None:
    """Only to read the cache of this account; it cannot log in."""
    try:
        return Client(load_config(ask_password=lambda _: ""))
    except ConfigError:
        return None


def explained(help_texts: dict[str, str]) -> Iterator[str]:
    """One line for each, cut to fit the terminal."""
    if len(help_texts) > 1 and len(set(help_texts.values())) == 1:  # says nothing about each
        yield from help_texts
        if text := next(iter(help_texts.values())):
            yield f"({text})"[: _terminal_width() - 1]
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
