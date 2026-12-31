"""Look up, describe and call the functions of the api package by name."""

import inspect
import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from types import ModuleType, UnionType
from typing import Final, get_args, get_origin, get_type_hints, is_typeddict

from . import api
from .client import Client
from .errors import InvalidInputError

type Operation = Callable[..., object]

# call() refuses values that still have one of these.
PLACEHOLDERS: Final[Mapping[object, str]] = {
    str: "<text>",
    int: "<whole number>",
    float: "<number>",
    bool: "<true or false>",
}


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


def template(function: Operation) -> dict[str, object]:
    """Every field with a placeholder that tells its type, nested ones written out."""
    hints = get_type_hints(function)
    return {name: _placeholder(hints[name]) for name in fields(function)}


def _placeholder(kind: object) -> object:
    if get_origin(kind) is UnionType:
        return _placeholder(get_args(kind)[0])  # the other one is None
    if get_origin(kind) is Sequence:
        return [_placeholder(get_args(kind)[0])]
    if is_typeddict(kind):
        return {name: _placeholder(hint) for name, hint in get_type_hints(kind).items()}
    return PLACEHOLDERS[kind]


def split_value(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not separator:
        raise InvalidInputError(f"expected name=value, got {text!r}")
    return name, value


def split_values(items: Iterable[str]) -> dict[str, str]:
    """name=value texts as a dict; the same name twice is a mistake."""
    result: dict[str, str] = {}
    for name, value in map(split_value, items):
        if name in result:
            raise InvalidInputError(f"{name} is given twice")
        result[name] = value
    return result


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
        raise InvalidInputError(f"{name}: expected {kind} as JSON, got {text!r}") from e


def check_values(function: Operation, values: Mapping[str, object]) -> None:
    """Refuse fields the operation does not have, and values of another type."""
    for name in values:
        _field(function, name)
    unfilled = [name for name, value in values.items() if _has_placeholder(value)]
    if unfilled:
        raise InvalidInputError(f"fill in or remove the placeholders in: {', '.join(unfilled)}")
    hints = get_type_hints(function)
    for name, value in values.items():
        _check_type(hints[name], value, name)


def call(client: Client, function: Operation, values: Mapping[str, object]) -> object:
    """Data for an operation that reads, a Change for one that modifies something."""
    check_values(function, values)
    missing = [
        name for name, p in fields(function).items() if p.default is p.empty and name not in values
    ]
    if missing:
        raise InvalidInputError(f"missing: {', '.join(missing)}")
    if "client" in inspect.signature(function).parameters:
        return function(client, **values)
    return function(**values)


def _check_type(kind: object, value: object, where: str) -> None:
    """Refuse a value that is not of this type, also deep inside a nested one."""
    if get_origin(kind) is UnionType:
        if value is not None:
            _check_type(get_args(kind)[0], value, where)
    elif get_origin(kind) is Sequence:
        if not isinstance(value, (list, tuple)):
            raise InvalidInputError(f"{where}: expected a list, got {value!r}")
        for i, item in enumerate(value):
            _check_type(get_args(kind)[0], item, f"{where}[{i}]")
    elif is_typeddict(kind):
        if not isinstance(value, Mapping):
            raise InvalidInputError(f"{where}: expected an object, got {value!r}")
        hints = get_type_hints(kind)
        for name, item in value.items():
            if name not in hints:
                raise InvalidInputError(f"no field {where}.{name}; there are: {', '.join(hints)}")
            _check_type(hints[name], item, f"{where}.{name}")
    else:
        expected = (int, float) if kind is float else kind
        fits = isinstance(expected, (type, tuple)) and isinstance(value, expected)
        if not fits or (isinstance(value, bool) and kind is not bool) or not _is_possible(value):
            raise InvalidInputError(f"{where}: expected {PLACEHOLDERS[kind]}, got {value!r}")


def _is_possible(value: object) -> bool:
    """No field takes a number below 0, and JSON has no infinity."""
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return not isinstance(value, (int, float)) or value >= 0


def _has_placeholder(value: object) -> bool:
    if isinstance(value, Mapping):
        return any(_has_placeholder(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_placeholder(v) for v in value)
    return value in PLACEHOLDERS.values()


def _field(function: Operation, name: str) -> inspect.Parameter:
    try:
        return fields(function)[name]
    except KeyError:
        raise InvalidInputError(
            f"no field {name!r}; there are: {', '.join(fields(function))}"
        ) from None


def _type_name(parameter: inspect.Parameter) -> str:
    name = inspect.formatannotation(parameter.annotation).removesuffix(" | None")
    return re.sub(r"collections\.abc\.|openprovider\.api\.\w+\.", "", name)
