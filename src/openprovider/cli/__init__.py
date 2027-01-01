"""openprovider - command line tool for the Openprovider API.

Commands that change something show the request and ask first."""

import logging
import os
import sys
from collections.abc import Sequence
from typing import Final

from ..errors import OpenproviderError
from .completion import complete
from .login import connect
from .output import allow_any_encoding, printable, show_line
from .parser import build_parser

EXIT_ERROR: Final = 1
EXIT_INTERRUPTED: Final = 130
EXIT_BROKEN_PIPE: Final = 141  # what a shell reports for SIGPIPE


class _Formatter(logging.Formatter):
    """Warnings can quote what the API says."""

    def format(self, record: logging.LogRecord) -> str:
        return printable(super().format(record))


def main(argv: Sequence[str] | None = None) -> None:
    allow_any_encoding()
    handler = logging.StreamHandler()
    handler.setFormatter(_Formatter("%(levelname)s %(message)s"))
    logging.basicConfig(handlers=[handler])
    parser = build_parser()
    complete(parser)
    args = parser.parse_args(argv)
    try:
        args.function(connect(args), args)
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader stopped early, as in "openprovider domains | head". Python would fail
        # again when it flushes standard output at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(EXIT_BROKEN_PIPE)
    except (OpenproviderError, ValueError) as e:
        show_line(f"error: {e}", sys.stderr)
        sys.exit(EXIT_ERROR)
    except EOFError:
        print("\nerror: no answer, so nothing was done", file=sys.stderr)
        sys.exit(EXIT_ERROR)
    except KeyboardInterrupt:
        sys.exit(EXIT_INTERRUPTED)
