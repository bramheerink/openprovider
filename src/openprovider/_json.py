"""Checked access to decoded JSON."""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from .errors import UnexpectedResponseError

type JsonObject = dict[str, object]


def as_object(value: object) -> JsonObject:
    if not isinstance(value, dict):
        raise UnexpectedResponseError(f"expected an object, got {value!r:.200}")
    return {str(k): v for k, v in value.items()}


def as_objects(value: object) -> list[JsonObject]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise UnexpectedResponseError(f"expected a list, got {value!r:.200}")
    return [as_object(v) for v in value]


def given(values: Mapping[str, object]) -> JsonObject:
    """Only the values that are not None."""
    return {k: v for k, v in values.items() if v is not None}


def get_object(data: Mapping[str, object], key: str) -> JsonObject:
    """The object at key; empty when missing, as the API leaves out empty fields."""
    value = data.get(key)
    return {} if value is None else as_object(value)


def get_objects(data: Mapping[str, object], key: str) -> list[JsonObject]:
    return as_objects(data.get(key))


def get_strings(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = data.get(key)
    if value is None:
        return ()
    if not isinstance(value, list):
        raise UnexpectedResponseError(f"{key}: expected a list, got {value!r:.200}")
    return tuple(str(v) for v in value)


def get_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    return "" if value is None else str(value)


def get_decimal(data: Mapping[str, object], key: str) -> Decimal | None:
    """An amount; None when missing or empty."""
    text = get_str(data, key)
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite():
        raise UnexpectedResponseError(f"{key}: expected a number, got {text!r:.200}")
    return value


def get_int(data: Mapping[str, object], key: str, default: int | None = None) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise UnexpectedResponseError(f"{key}: expected an integer, got {value!r:.200}")
    return value
