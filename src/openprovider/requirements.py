"""Extra data that some extensions ask for, as the API describes it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from . import api
from ._json import JsonObject, get_objects, get_str
from .client import Client


@dataclass(frozen=True)
class Requirement:
    name: str
    description: str
    required: bool
    options: Mapping[str, str]
    """Allowed values with their meaning; empty when any value will do."""


def _parse(raw: JsonObject) -> Requirement:
    return Requirement(
        name=get_str(raw, "name"),
        description=get_str(raw, "description"),
        required=raw.get("required") is True,
        options={
            get_str(o, "value"): get_str(o, "description") for o in get_objects(raw, "options")
        },
    )


def for_domain(client: Client, extension: str, operation: str = "create") -> list[Requirement]:
    """What to send with the domain. operation is "create" or "transfer"."""
    found = api.domains.get_additional_data(
        client, domain_extension=extension.lstrip("."), operation=operation
    )
    return [_parse(r) for r in found]


def for_owner(client: Client, extension: str) -> list[Requirement]:
    """What the owner's contact handle must have."""
    found = api.domains.get_customer_additional_data(client, domain_extension=extension.lstrip("."))
    return [_parse(r) for r in found]


def problems(requirements: Sequence[Requirement], data: Mapping[str, str]) -> list[str]:
    """Why data does not meet the requirements; empty when it does."""
    result = []
    for r in requirements:
        value = data.get(r.name)
        if value is None:
            if r.required:
                result.append(f"{r.name} is required")
        elif r.options and value not in r.options:
            result.append(f"{r.name} must be one of {', '.join(r.options)}")
    return result
