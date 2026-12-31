"""Credentials from the environment or ~/.config/openprovider/credentials."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from .errors import ConfigError

DEFAULT_API_URL: Final = "https://api.openprovider.eu/v1beta"
DEFAULT_IP: Final = "0.0.0.0"
CREDENTIALS_FILE: Final = Path("~/.config/openprovider/credentials")
CACHE_DIR: Final = Path("~/.cache/openprovider")
KEYS: Final = ("OP_USERNAME", "OP_PASSWORD", "OP_IP", "OP_API")


@dataclass(frozen=True)
class Config:
    username: str
    password: str = field(repr=False)
    ip: str = DEFAULT_IP
    api_url: str = DEFAULT_API_URL
    cache_dir: Path | None = None
    """Where to keep the login token and price list between runs; None keeps nothing."""


def load_config(path: Path = CREDENTIALS_FILE) -> Config:
    """Read KEY=VALUE lines from path; environment variables take precedence."""
    path = path.expanduser()
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.strip().partition("=")
            if separator and not key.startswith("#"):
                values[key.strip()] = value.strip().strip('"').strip("'")
    values.update({key: os.environ[key] for key in KEYS if os.environ.get(key)})
    if not values.get("OP_USERNAME") or not values.get("OP_PASSWORD"):
        raise ConfigError(f"no credentials: set OP_USERNAME and OP_PASSWORD, or put them in {path}")
    return Config(
        username=values["OP_USERNAME"],
        password=values["OP_PASSWORD"],
        ip=values.get("OP_IP") or DEFAULT_IP,
        api_url=values.get("OP_API") or DEFAULT_API_URL,
        cache_dir=CACHE_DIR.expanduser(),
    )
