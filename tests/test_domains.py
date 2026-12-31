from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal

import pytest
from conftest import FakeApi, tld

from openprovider import Change, Client, NotFoundError, PremiumNameError, domains
from openprovider.domains import DomainName, Settings

OWNER_ONLY = {
    "owner_handle": "XX1",
    "admin_handle": "XX1",
    "tech_handle": "XX1",
    "billing_handle": "XX1",
    "autorenew": "default",
}


@pytest.fixture
def example(api: FakeApi, client: Client) -> domains.Domain:
    api.lists["/domains"] = [
        {"id": 6, "domain": {"name": "my-example", "extension": "com"}},
        {
            "id": 7,
            "domain": {"name": "example", "extension": "com"},
            "status": "ACT",
            "expiration_date": "2027-12-30 23:59:59",
            "autorenew": "on",
            "name_servers": [{"name": "ns1.example.net"}, {"name": "ns2.example.net"}],
        },
    ]
    return domains.get_domain(client, "Example.com.")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("example.com", DomainName("example", "com")),
        (" Example.CO.UK. ", DomainName("example", "co.uk")),
    ],
)
def test_parse_domain(text: str, expected: DomainName) -> None:
    assert domains.parse_domain(text) == expected


@pytest.mark.parametrize("text", ["", "example", ".com", "example."])
def test_not_a_domain(text: str) -> None:
    with pytest.raises(ValueError, match="not a domain name"):
        domains.parse_domain(text)


def test_get_domain_matches_the_whole_name(example: domains.Domain) -> None:
    assert (example.id, str(example.name), example.expires) == (7, "example.com", "2027-12-30")
    assert example.nameservers == ("ns1.example.net", "ns2.example.net")


def test_get_domain_that_is_not_ours(api: FakeApi, client: Client) -> None:
    api.lists["/domains"] = []
    with pytest.raises(NotFoundError, match=r"example\.org"):
        domains.get_domain(client, "example.org")


def test_settings_default_to_the_owner() -> None:
    assert Settings(owner="XX1").as_json() == OWNER_ONLY


def test_settings_with_everything() -> None:
    settings = Settings(
        owner="XX1",
        admin="XX2",
        tech="XX2",
        autorenew="off",
        nameservers=["ns1.example.net"],
        additional_data={"legal_type": "CCT"},
    )
    assert settings.handles == ["XX1", "XX2"]
    assert settings.as_json() == {
        **OWNER_ONLY,
        "admin_handle": "XX2",
        "tech_handle": "XX2",
        "autorenew": "off",
        "name_servers": [{"name": "ns1.example.net", "seq_nr": 0}],
        "additional_data": {"legal_type": "CCT"},
    }


@pytest.mark.parametrize(
    ("settings", "imports"),
    [
        (Settings(owner="XX1"), True),
        (Settings(owner="XX1", ns_group="mine"), False),
        (Settings(owner="XX1", nameservers=["ns1.example.net"]), False),
    ],
)
def test_transfer_keeps_nameservers_unless_told_otherwise(
    settings: Settings, imports: bool
) -> None:
    body = domains.transfer_domain("example.com", settings, "c0de").body
    assert body is not None
    assert body.get("import_nameservers_from_registry", False) is imports


def test_delete_options(example: domains.Domain) -> None:
    assert not domains.delete_domain(example).params
    everything = domains.delete_domain(example, skip_quarantine=True, force=True)
    assert everything.params == {"skip_soft_quarantine": True, "force_delete": True}


def test_private_whois_only_where_allowed(example: domains.Domain) -> None:
    assert domains.set_private_whois(example, False).body == {"is_private_whois_enabled": False}
    with pytest.raises(ValueError, match=r"\.com has no private WHOIS"):
        domains.set_private_whois(example, True)


def test_trade_keeps_what_is_not_given(example: domains.Domain) -> None:
    current = replace(example, raw={"admin_handle": "XX2", "tech_handle": "XX3"})
    change = domains.trade_domain(current, Settings(owner="XX1", tech="XX4"))
    assert change.body == {
        "domain": {"name": "example", "extension": "com"},
        "owner_handle": "XX1",
        "admin_handle": "XX2",
        "tech_handle": "XX4",
        "autorenew": "on",
    }


def test_trade_does_not_send_the_accepted_price(example: domains.Domain) -> None:
    body = domains.trade_domain(example, _agree(Decimal(5))).body
    assert body is not None
    assert "accept_premium_fee" not in body


@pytest.mark.parametrize(
    ("change", "price"),
    [
        (lambda d, fee: domains.create_domain(str(d.name), _agree(fee)), 5),
        (lambda d, fee: domains.transfer_domain(str(d.name), _agree(fee), "c0de"), 5),
        (lambda d, fee: domains.trade_domain(d, _agree(fee)), 5),
        (lambda d, fee: domains.renew_domain(d, 2, accept_premium_fee=fee), 16),
        (lambda d, fee: domains.restore_domain(d, accept_premium_fee=fee), 5),
    ],
    ids=["register", "transfer", "trade", "renew", "restore"],
)
def test_premium_name_costs_nothing_until_its_price_is_accepted(
    api: FakeApi,
    client: Client,
    example: domains.Domain,
    change: Callable[[domains.Domain, Decimal | None], Change],
    price: int,
) -> None:
    api.tlds = [tld("com", 5, 8)]
    api.premium = {"example.com"}
    for fee in (None, Decimal(price - 1), Decimal(price + 1)):
        with pytest.raises(PremiumNameError, match=f"premium name: {price}.00 EUR"):
            client.apply(change(example, fee))
    assert api.writes == []
    client.apply(change(example, Decimal(price)))
    assert len(api.writes) == 1
    api.premium = set()
    client.apply(change(example, None))
    assert len(api.writes) == 2


def _agree(fee: Decimal | None) -> Settings:
    return Settings(owner="XX1", accept_premium_fee=fee)
