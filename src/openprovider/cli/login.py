"""How openprovider gets the credentials it logs in with."""

import argparse
import getpass
import sys

from .. import _validate
from ..client import Client
from ..config import CREDENTIALS_FILE, Config, load_config, save_credentials
from ..errors import MissingCredentialsError
from .stdin import ask, is_yes


def connect(args: argparse.Namespace) -> Client:
    """A client that asks for what is not stored, when there is someone to ask."""
    is_new_login = getattr(args, "new", False)
    if not sys.stdin.isatty():
        if is_new_login:
            raise ValueError("--new asks for your credentials, so it needs a terminal")
        try:
            return Client(load_config(ask_password=_nobody_to_ask))
        except MissingCredentialsError as e:
            raise MissingCredentialsError(
                f"{e}, or run openprovider login --new in a terminal"
            ) from e
    if is_new_login:
        return Client(_ask_credentials())
    try:
        return Client(load_config(ask_password=_ask_password))
    except MissingCredentialsError:
        return Client(load_config(username=_ask_username(), ask_password=_ask_password))


def cmd_login(client: Client, args: argparse.Namespace) -> None:
    client.login()
    if args.new and not args.dry_run:
        _store(client.config)  # only now that they proved to be right
    print("ok, token cached in", client.config.cache_dir, file=sys.stderr)


def _ask_credentials() -> Config:
    """The username and password as typed, whatever is stored."""
    username = _ask_username()
    return load_config(username=username, password=_ask_password(username))


def _store(config: Config) -> None:
    path = CREDENTIALS_FILE.expanduser()
    keep = is_yes(ask(f"Store the password in {path} too? [y/N] "))
    password = config.password if keep and isinstance(config.password, str) else None
    save_credentials(config.username, password)
    print(f"stored {'username and password' if keep else 'username'}", file=sys.stderr)


def _ask_username() -> str:
    return _validate.text(ask("Openprovider username: "), "the username")


def _ask_password(username: str) -> str:
    typed = getpass.getpass(f"Openprovider password for {username}: ")
    return _validate.text(typed, "the password")


def _nobody_to_ask(username: str) -> str:
    raise MissingCredentialsError(
        f"no password for {username}: run openprovider login in a terminal first, or set "
        "OPENPROVIDER_PASSWORD or OPENPROVIDER_PASSWORD_COMMAND"
    )
