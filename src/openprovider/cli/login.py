"""How openprovider gets the credentials it logs in with."""

import argparse
import getpass
import sys
from dataclasses import replace

from ..client import Client
from ..config import CREDENTIALS_FILE, load_config, save_credentials
from ..errors import MissingCredentialsError
from .stdin import ask, is_yes


def connect() -> Client:
    """A client that asks for what is not stored, when there is someone to ask."""
    if not sys.stdin.isatty():
        return Client()
    try:
        return Client(load_config(ask_password=_ask_password))
    except MissingCredentialsError:
        return Client(load_config(username=_ask_username(), ask_password=_ask_password))


def cmd_login(client: Client, args: argparse.Namespace) -> None:
    if args.new:
        client = _sign_in(client, save=not args.dry_run)
    else:
        client.login()
    print("ok, token cached in", client.config.cache_dir)


def _sign_in(client: Client, *, save: bool) -> Client:
    """Ask for everything, and store it only after it proved to be right."""
    if not sys.stdin.isatty():
        raise ValueError("--new asks for your credentials, so it needs a terminal")
    username = _ask_username()
    password = _ask_password(username)
    client = Client(replace(client.config, username=username, password=password))
    client.login()
    if save:
        path = CREDENTIALS_FILE.expanduser()
        keep = is_yes(ask(f"Store the password in {path} too? [y/N] "))
        save_credentials(username, password if keep else None)
        print(f"stored {'username and password' if keep else 'username'}", file=sys.stderr)
    return client


def _ask_username() -> str:
    return ask("Openprovider username: ")


def _ask_password(username: str) -> str:
    return getpass.getpass(f"Openprovider password for {username}: ")
