"""Look up, describe and call the functions of the api package by name."""

import inspect
import json
import re
from collections.abc import Callable, Mapping
from types import ModuleType

from . import api
from .client import Client

type Operation = Callable[..., object]


def all_operations() -> dict[str, Operation]:
    """Every operation by its name, such as "ssl.list_orders"."""
    return {
        f"{section}.{name}": function
        for section in api.__all__
        for name, function in _functions(getattr(api, section))
    }


def _functions(module: ModuleType) -> list[tuple[str, Operation]]:
    return [
        (name, function)
        for name, function in inspect.getmembers(module, inspect.isfunction)
        if function.__module__ == module.__name__
    ]


def summary(function: Operation) -> str:
    return (inspect.getdoc(function) or "").partition("\n")[0]


def fields(function: Operation) -> dict[str, inspect.Parameter]:
    """What the caller fills in: every parameter except the client."""
    parameters = inspect.signature(function).parameters
    return {name: p for name, p in parameters.items() if name != "client"}


def describe(name: str, function: Operation) -> str:
    usage = [name]
    for field, parameter in fields(function).items():
        text = f"{field}={_type_name(parameter)}"
        usage.append(text if parameter.default is parameter.empty else f"[{text}]")
    return "\n    ".join(usage) + "\n\n" + (inspect.getdoc(function) or "")


def split_value(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not separator:
        raise ValueError(f"expected name=value, got {text!r}")
    return name, value


def parse_value(function: Operation, name: str, text: str) -> object:
    """Text from the command line as the type the field has. Nested values are JSON."""
    parameter = _field(function, name)
    kind = _type_name(parameter)
    if kind == "str":
        return text
    if kind == "Sequence[str]" and not text.startswith("["):
        return text.split(",")
    try:
        return json.loads(text)
    except ValueError as e:
        raise ValueError(f"{name}: expected {kind} as JSON, got {text!r}") from e


def call(client: Client, function: Operation, values: Mapping[str, object]) -> object:
    """Data for an operation that reads, a Change for one that modifies something."""
    for name in values:
        _field(function, name)
    missing = [
        name for name, p in fields(function).items() if p.default is p.empty and name not in values
    ]
    if missing:
        raise ValueError(f"missing: {', '.join(missing)}")
    if "client" in inspect.signature(function).parameters:
        return function(client, **values)
    return function(**values)


def _field(function: Operation, name: str) -> inspect.Parameter:
    try:
        return fields(function)[name]
    except KeyError:
        raise ValueError(f"no field {name!r}; there are: {', '.join(fields(function))}") from None


def _type_name(parameter: inspect.Parameter) -> str:
    name = inspect.formatannotation(parameter.annotation).removesuffix(" | None")
    return re.sub(r"collections\.abc\.|openprovider\.api\.\w+\.", "", name)
