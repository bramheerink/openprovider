from collections.abc import Callable
from decimal import Decimal

import pytest
from conftest import FakeApi, tld

from openprovider import Client, Price, dns, preflight
from openprovider.domains import Settings


@pytest.fixture(autouse=True)
def account(api: FakeApi) -> None:
    api.tlds = [tld("aa", 5, 8)]
    api.objects = {
        "/customers/XX1": {"handle": "XX1", "company_name": "Example BV"},
        "/resellers": {"balance": 12.5, "vatperc": 21},
        "/resellers/settings": {"signed_contracts": [{"type": "aa", "is_signed": True}]},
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
        Settings(owner="XX1", tech="XX1", additional_data={"legal_type": "CCT"}),
        years=2,
        max_renew=Decimal(8),
    )
    assert failures(checks) == []
    assert [c.subject for c in checks] == [
        "availability",
        "renewal",
        "cost",
        "extra data",
        "contract",
        "contact XX1",
    ]
    assert api.writes == []


def test_every_reason_is_reported_at_once(api: FakeApi, client: Client) -> None:
    api.taken = {"s2s.aa"}
    checks = preflight.registration(
        client, "s2s.aa", Settings(owner="XX2"), years=3, max_renew=Decimal(7)
    )
    assert failures(checks) == [
        "availability: active",
        "renewal: 8.00 EUR a year, above 7",
        "cost: 15.00 EUR excluding VAT, 18.15 EUR including 21%; balance 12.50, -5.65 afterwards",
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


def test_transfer(api: FakeApi, client: Client) -> None:
    api.lists["/domains"] = [{"id": 1, "domain": {"name": "ours", "extension": "aa"}}]
    api.taken = {"theirs.aa", "ours.aa"}
    complete = Settings(owner="XX1", additional_data={"legal_type": "CCT"})
    assert failures(preflight.transfer(client, "theirs.aa", complete)) == []
    assert failures(preflight.transfer(client, "ours.aa", complete)) == [
        "account: already in this account"
    ]
    assert failures(preflight.transfer(client, "free.aa", complete)) == ["domain: not registered"]


@pytest.mark.parametrize(("balance", "affordable"), [("7.94", True), ("7.93", False)])
def test_cost_includes_vat(balance: str, affordable: bool) -> None:
    cost = preflight.Cost(Price(Decimal("6.56"), "EUR"), Decimal(21), Decimal(balance), False)
    assert str(cost.total) == "7.94 EUR"
    assert cost.is_affordable is affordable


def test_renewal_for_more_years(client: Client) -> None:
    [check] = preflight.renewal(client, "s2s.aa", 2)
    assert (check.ok, check.detail.partition(",")[0]) == (False, "16.00 EUR excluding VAT")


def test_cost_without_vat() -> None:
    cost = preflight.Cost(Price(Decimal("6.56"), "EUR"), Decimal(0), Decimal(10), False)
    assert str(cost) == "6.56 EUR; balance 10.00, 3.44 afterwards"


@pytest.mark.parametrize("allowed", [True, False])
def test_private_whois(api: FakeApi, client: Client, allowed: bool) -> None:
    api.objects["/tlds/aa"] = {"name": "aa", "is_private_whois_allowed": allowed}
    settings = Settings(owner="XX1", private_whois=True, additional_data={"legal_type": "CCT"})
    expected = [] if allowed else ["private WHOIS: not for .aa"]
    assert failures(preflight.registration(client, "s2s.aa", settings)) == expected


@pytest.mark.parametrize("check", [preflight.registration, preflight.transfer])
def test_unsigned_contract(
    api: FakeApi, client: Client, check: Callable[..., list[preflight.Check]]
) -> None:
    api.objects["/resellers/settings"] = {"signed_contracts": [{"type": "aa", "is_signed": False}]}
    api.lists["/domains"] = []
    checks = check(client, "s2s.aa", Settings(owner="XX1"))
    assert "contract: sign the one for .aa on the website" in failures(checks)


def test_extension_without_contract(api: FakeApi, client: Client) -> None:
    api.objects["/resellers/settings"] = {"signed_contracts": [{"type": "bb", "is_signed": False}]}
    checks = preflight.registration(client, "s2s.aa", Settings(owner="XX1"))
    assert preflight.Check("contract", True, "none listed for .aa") in checks
