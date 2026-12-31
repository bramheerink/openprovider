from decimal import Decimal

import pytest
from conftest import FakeApi, tld

from openprovider import Client, dns, preflight


@pytest.fixture(autouse=True)
def account(api: FakeApi) -> None:
    api.tlds = [tld("aa", 5, 8)]
    api.objects = {
        "/customers/XX1": {"handle": "XX1", "company_name": "Example BV"},
        "/resellers": {"balance": 12},
        "/domains/additional-data": [{"name": "legal_type", "required": True}],
    }
    api.lists = {"/dns/zones": [{"name": "example.com"}]}
    api.records = [{"type": "A", "name": "www.example.com", "value": "192.0.2.1"}]


def failures(checks: list[preflight.Check]) -> list[str]:
    return [f"{c.subject}: {c.detail}" for c in checks if not c.ok]


def test_registration_that_would_work(api: FakeApi, client: Client) -> None:
    checks = preflight.registration(
        client,
        "s2s.aa",
        ["XX1", "XX1"],
        years=2,
        additional_data={"legal_type": "CCT"},
        max_renew=Decimal(8),
    )
    assert failures(checks) == []
    assert [c.subject for c in checks] == [
        "availability",
        "renewal",
        "balance",
        "extra data",
        "contact XX1",
    ]
    assert api.writes == []


def test_every_reason_is_reported_at_once(api: FakeApi, client: Client) -> None:
    api.taken = {"s2s.aa"}
    checks = preflight.registration(client, "s2s.aa", ["XX2"], years=3, max_renew=Decimal(7))
    assert failures(checks) == [
        "availability: active",
        "renewal: 8.00 EUR a year, above 7",
        "balance: 12.00, costs 15.00 EUR excluding VAT",
        "extra data: legal_type is required",
        "contact XX2: no such path",
    ]


def test_new_zone(client: Client) -> None:
    assert failures(preflight.new_zone(client, "example.org")) == []
    assert failures(preflight.new_zone(client, "Example.com.")) == ["zone: already exists"]


@pytest.mark.parametrize(
    ("zone", "value", "expected"),
    [
        ("example.com", "192.0.2.2", []),
        ("example.com", "192.0.2.1", ["record: already exists"]),
        ("example.org", "192.0.2.1", ["zone: not found in this account"]),
    ],
)
def test_new_record(client: Client, zone: str, value: str, expected: list[str]) -> None:
    record = dns.make_record(zone, "A", "www", value)
    assert failures(preflight.new_record(client, zone, record)) == expected
