import pytest

from openprovider import customers
from openprovider.customers import Customer, Details

CURRENT = Customer(
    handle="XX1",
    company="Example BV",
    name="Ann Lee",
    email="ann@example.com",
    raw={
        "address": {"street": "Dam", "number": "1", "city": "Amsterdam", "country": "NL"},
        "additional_data": {"company_url": "https://example.com"},
    },
)


def test_update_sends_only_what_changes() -> None:
    change = customers.update_customer(CURRENT, Details(email="new@example.com"))
    assert (change.method, change.path) == ("PUT", "customers/XX1")
    assert change.body == {"email": "new@example.com"}


def test_update_keeps_the_rest_of_a_nested_object() -> None:
    change = customers.update_customer(CURRENT, Details(number="2", registration_number="123"))
    assert change.body == {
        "address": {"street": "Dam", "number": "2", "city": "Amsterdam", "country": "NL"},
        "additional_data": {
            "company_url": "https://example.com",
            "company_registration_number": "123",
        },
    }


def test_a_field_can_be_emptied() -> None:
    assert customers.update_customer(CURRENT, Details(comments="")).body == {"comments": ""}


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("+31 20 1234567", ("+31", "20", "1234567")),
        ("+31 020 123 45 67", ("+31", "20", "1234567")),
        ("+1-212-5550100", ("+1", "212", "5550100")),
        ("+1 212 555-0100", ("+1", "212", "5550100")),
        ("+39 06 12345678", ("+39", "06", "12345678")),
    ],
)
def test_phone(text: str, parts: tuple[str, str, str]) -> None:
    assert tuple(customers.parse_phone(text).values()) == parts


@pytest.mark.parametrize("text", ["0201234567", "+31201234567", "020 1234567", "+31 20 x", ""])
def test_unclear_phone_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"\+31 20 1234567"):
        customers.parse_phone(text)
