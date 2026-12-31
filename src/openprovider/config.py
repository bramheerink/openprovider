"""Credentials from the environment or ~/.config/openprovider/credentials."""

import logging
import os
import shlex
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

from . import _validate
from ._files import write_private
from .errors import ConfigError, MissingCredentialsError

DEFAULT_API_URL: Final = "https://api.openprovider.eu/v1beta"
DEFAULT_IP: Final = "0.0.0.0"
CREDENTIALS_FILE: Final = Path("~/.config/openprovider/credentials")
CACHE_DIR: Final = Path("~/.cache/openprovider")
LOCAL_HOSTS: Final = ("localhost", "127.0.0.1", "::1")
PASSWORD_KEYS: Final = ("OPENPROVIDER_PASSWORD", "OPENPROVIDER_PASSWORD_COMMAND")
KEYS: Final = ("OPENPROVIDER_USERNAME", *PASSWORD_KEYS, "OPENPROVIDER_IP", "OPENPROVIDER_API")

log = logging.getLogger("openprovider")


@dataclass(frozen=True)
class Config:
    username: str
    password: str | Callable[[], str] = field(repr=False)
    """The password, or a function that gets it. That is only called to log in."""
    ip: str = DEFAULT_IP
    api_url: str = DEFAULT_API_URL
    cache_dir: Path | None = None
    """Where to keep the login token and price list between runs; None keeps nothing."""

    def __post_init__(self) -> None:
        try:
            url = urlsplit(self.api_url)
        except ValueError as e:
            raise ConfigError(f"not a web address: OPENPROVIDER_API={self.api_url}: {e}") from e
        if not url.hostname or url.scheme not in ("http", "https"):
            raise ConfigError(f"not a web address: OPENPROVIDER_API={self.api_url}")
        if url.scheme == "http" and url.hostname not in LOCAL_HOSTS:
            raise ConfigError(
                "OPENPROVIDER_API must start with https://, or your password is sent readable"
            )
        try:
            ip_address(self.ip)
        except ValueError:
            raise ConfigError(f"not an IP address: OPENPROVIDER_IP={self.ip}") from None


def _unquoted(value: str) -> str:
    is_quoted = len(value) > 1 and value[0] == value[-1] and value[0] in "\"'"
    return value[1:-1] if is_quoted else value


def load_config(
    path: Path = CREDENTIALS_FILE,
    *,
    username: str | None = None,
    password: str | None = None,
    ask_password: Callable[[str], str] | None = None,
) -> Config:
    """Read KEY=VALUE lines from path; environment variables take precedence.

    username and password replace what is stored. ask_password gets the username, and is
    called to log in when there is no password.
    """
    path = path.expanduser()
    values = _read_file(path)
    from_environment = {key: os.environ[key] for key in KEYS if os.environ.get(key)}
    if any(key in from_environment for key in PASSWORD_KEYS):
        values = {key: value for key, value in values.items() if key not in PASSWORD_KEYS}
    values |= from_environment
    username = username or values.get("OPENPROVIDER_USERNAME")
    if not username:
        raise MissingCredentialsError(
            f"no username: set OPENPROVIDER_USERNAME, in the environment or in {path}"
        )
    return Config(
        username=username,
        password=password or _password(values, username, ask_password),
        ip=values.get("OPENPROVIDER_IP") or DEFAULT_IP,
        api_url=values.get("OPENPROVIDER_API") or DEFAULT_API_URL,
        cache_dir=CACHE_DIR.expanduser(),
    )


def save_credentials(username: str, password: str | None, path: Path = CREDENTIALS_FILE) -> None:
    """Store the username, and the password if given. Other lines in the file stay."""
    path = path.expanduser()
    # A line break in one of them would add a setting.
    _validate.text(username, "the username")
    if password is not None:
        _validate.text(password, "the password")
    replaced = {"OPENPROVIDER_USERNAME", "OPENPROVIDER_PASSWORD"}
    if password is not None:
        replaced.add("OPENPROVIDER_PASSWORD_COMMAND")
    kept = [line for line in _read_lines(path) if _parse_line(line)[0] not in replaced]
    new = [f'OPENPROVIDER_USERNAME="{username}"']
    if password is not None:
        new.append(f'OPENPROVIDER_PASSWORD="{password}"')
    write_private(path, "\n".join([*new, *kept]) + "\n")


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"cannot read {path}: {e}") from e


def _read_file(path: Path) -> dict[str, str]:
    values = dict(map(_parse_line, _read_lines(path)))
    if values.get("OPENPROVIDER_PASSWORD") and path.stat().st_mode & (stat.S_IRGRP | stat.S_IROTH):
        log.warning("others can read your password: chmod 600 %s", path)
    return values


def _parse_line(line: str) -> tuple[str, str]:
    """Key and value; the key is empty for a comment or anything else."""
    key, separator, value = line.strip().partition("=")
    if not separator or key.startswith("#"):
        return "", ""
    return key.removeprefix("export ").strip(), _unquoted(value.strip())


def _password(
    values: dict[str, str], username: str, ask: Callable[[str], str] | None
) -> str | Callable[[], str]:
    password, command = (values.get(key) for key in PASSWORD_KEYS)
    if password and command:
        raise ConfigError("set OPENPROVIDER_PASSWORD or OPENPROVIDER_PASSWORD_COMMAND, not both")
    if password:
        return password
    if command:
        return lambda: _run_password_command(command)
    if ask:
        return lambda: ask(username)
    raise MissingCredentialsError(
        "no password: set OPENPROVIDER_PASSWORD or OPENPROVIDER_PASSWORD_COMMAND"
    )


def _run_password_command(command: str) -> str:
    """The first line the command prints. It can use the terminal to ask you something."""
    # Input that is not from a terminal is for openprovider, such as names to check.
    stdin = None if sys.stdin and sys.stdin.isatty() else subprocess.DEVNULL
    try:
        done = subprocess.run(
            shlex.split(command), stdin=stdin, stdout=subprocess.PIPE, text=True, check=False
        )
    except (OSError, ValueError) as e:
        raise ConfigError(f"OPENPROVIDER_PASSWORD_COMMAND failed: {e}") from e
    if done.returncode != 0:  # without the command itself: its arguments can be secret
        raise ConfigError(f"OPENPROVIDER_PASSWORD_COMMAND failed with status {done.returncode}")
    password = done.stdout.partition("\n")[0].rstrip("\r")
    if not password:
        raise ConfigError("OPENPROVIDER_PASSWORD_COMMAND printed nothing")
    return password
