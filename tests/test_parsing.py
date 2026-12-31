from decimal import Decimal

import pytest

from openprovider import Price, UnexpectedResponseError
from openprovider._json import as_object, as_objects, get_int, get_object, get_strings, given
from openprovider.money import parse_price


def test_price() -> None:
    price = parse_price({"reseller": {"price": 6.56, "currency": "EUR"}})
    assert price == Price(Decimal("6.56"), "EUR")
    assert str(price) == "6.56 EUR"


@pytest.mark.parametrize("group", [{}, {"reseller": {}}, {"reseller": {"price": None}}])
def test_no_price(group: dict[str, object]) -> None:
    assert parse_price(group) is None


@pytest.mark.parametrize("amount", ["6.56", True, []])
def test_strange_price(amount: object) -> None:
    with pytest.raises(UnexpectedResponseError):
        parse_price({"reseller": {"price": amount}})


@pytest.mark.parametrize(
    ("amount", "years", "expected"), [("20", 2, "10.00"), ("10", 3, "3.33"), ("5.5", 1, "5.50")]
)
def test_price_per_year(amount: str, years: int, expected: str) -> None:
    assert Price(Decimal(amount), "EUR").per_year(years).amount == Decimal(expected)


def test_missing_fields_are_empty() -> None:
    assert get_object({}, "a") == {}
    assert get_strings({"a": None}, "a") == ()
    assert as_objects(None) == []
    assert get_int({}, "a", 1) == 1


def test_wrong_types_are_errors() -> None:
    for parse in (
        lambda: as_object([]),
        lambda: as_objects({}),
        lambda: as_objects([1]),
        lambda: get_strings({"a": "b"}, "a"),
        lambda: get_int({"a": True}, "a"),
        lambda: get_int({}, "a"),
    ):
        with pytest.raises(UnexpectedResponseError):
            parse()


def test_given_keeps_false_and_empty_values() -> None:
    assert given({"a": None, "b": False, "c": "", "d": 0}) == {"b": False, "c": "", "d": 0}
