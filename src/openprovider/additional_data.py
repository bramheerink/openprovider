"""Extra data that some extensions ask for, as the API describes it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from . import _validate, api
from ._json import JsonObject, get_objects, get_str
from .api.domains import DomainAdditionalData
from .client import Client


@dataclass(frozen=True)
class Specification:
    name: str
    description: str
    required: bool
    options: Mapping[str, str]
    """Allowed values with their meaning; empty when any value will do."""


def _parse(raw: JsonObject) -> Specification:
    return Specification(
        name=get_str(raw, "name"),
        description=get_str(raw, "description"),
        required=raw.get("required") is True,
        options={
            get_str(o, "value"): get_str(o, "description") for o in get_objects(raw, "options")
        },
    )


def get_additional_data(
    client: Client, extension: str, operation: str = "create"
) -> list[Specification]:
    """What to send with the domain. operation is "create" or "transfer"."""
    found = api.domains.get_additional_data(
        client, domain_extension=_validate.extension(extension), operation=operation
    )
    return [_parse(r) for r in found]


def get_customer_additional_data(client: Client, extension: str) -> list[Specification]:
    """What the owner's contact handle must have."""
    found = api.domains.get_customer_additional_data(
        client, domain_extension=_validate.extension(extension)
    )
    return [_parse(r) for r in found]


def problems(requirements: Sequence[Specification], data: Mapping[str, str]) -> list[str]:
    """Why data does not meet the requirements; empty when it does."""
    known = {r.name for r in requirements} | DomainAdditionalData.__annotations__.keys()
    result = [f"{name} is not a field of the API" for name in data if name not in known]
    for r in requirements:
        value = data.get(r.name, "")
        if not value.strip():
            if r.required:
                result.append(f"{r.name} is required")
        elif r.options and value not in r.options:
            result.append(f"{r.name} must be one of {', '.join(r.options)}")
    return result
