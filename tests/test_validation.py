"""Wrong input is refused before anything is sent."""

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import FakeApi, tld

from openprovider import (
    Change,
    Client,
    Config,
    ConfigError,
    InvalidInputError,
    UnexpectedResponseError,
    additional_data,
    api,
    customers,
    dns,
    domains,
    load_config,
    operations,
    search,
    tlds,
)
from openprovider._json import get_decimal
from openprovider._validate import api_path, extension
from openprovider.customers import Customer, Details
from openprovider.domains import Domain, DomainName, Settings
from openprovider.money import parse_price

OWNER = Settings(owner="XX1")
DOMAIN = Domain(
    id=1,
    name=DomainName("example", "com"),
    status="ACT",
    expires="",
    autorenew="on",
    nameservers=(),
    ns_group="",
    is_private_whois_enabled=False,
    is_private_whois_allowed=True,
    raw={},
)
DETAILS = Details(
    email="ann@example.com",
    phone="+31 20 1234567",
    street="Dam",
    number="1",
    zipcode="1012JS",
    city="Amsterdam",
    country="nl",
)

WRONG: dict[str, Callable[[], object]] = {
    "years 0": lambda: domains.create_domain("example.com", OWNER, 0),
    "years 11": lambda: domains.renew_domain(DOMAIN, 11),
    "no owner": lambda: Settings(owner=""),
    "tech is a path": lambda: Settings(owner="XX1", tech="../XX2"),
    "autorenew": lambda: domains.set_autorenew(DOMAIN, "yes"),
    "autorenew setting": lambda: Settings(owner="XX1", autorenew="yes"),
    "nameservers and group": lambda: Settings(owner="XX1", nameservers=["a.nl"], ns_group="b"),
    "no nameservers": lambda: domains.set_nameservers(DOMAIN, []),
    "one nameserver": lambda: domains.set_nameservers(DOMAIN, ["ns1.a.nl"]),
    "one nameserver in a group": lambda: dns.create_group("mine", ["ns1.a.nl"]),
    "nameservers and a group": lambda: domains.update_domain(
        DOMAIN, {"ns_group": "mine", "name_servers": [{"name": "ns1.a.nl"}, {"name": "ns2.a.nl"}]}
    ),
    "nameserver twice": lambda: domains.set_nameservers(DOMAIN, ["ns1.a.nl", "NS1.a.nl."]),
    "nameserver is an address": lambda: domains.set_nameservers(DOMAIN, ["192.0.2.1"]),
    "nameserver is a url": lambda: dns.create_group("mine", ["http://ns1.example.net"]),
    "no group name": lambda: dns.delete_group(""),
    "no domain fields": lambda: domains.update_domain(DOMAIN, {}),
    "no auth code": lambda: domains.transfer_domain("example.com", OWNER, " "),
    "no trade code": lambda: domains.trade_domain(DOMAIN, OWNER, ""),
    "trade with private WHOIS": lambda: domains.trade_domain(
        DOMAIN, Settings(owner="XX1", private_whois=True)
    ),
    "premium fee": lambda: Settings(owner="XX1", accept_premium_fee=Decimal("NaN")),
    "negative premium fee": lambda: Settings(owner="XX1", accept_premium_fee=Decimal(-1)),
    "domain field id": lambda: domains.update_domain(DOMAIN, {"id": 9}),
    "domain field without value": lambda: domains.update_domain(DOMAIN, {"is_locked": None}),
    "nameserver address": lambda: domains.update_domain(
        DOMAIN, {"name_servers": [{"name": "ns1.a.nl", "ip": "hello"}]}
    ),
    "SRV port": lambda: dns.make_record("a.nl", "SRV", "_x", "5 99999 sip.a.nl", priority=1),
    "SRV address": lambda: dns.make_record("a.nl", "SRV", "_x", "5 1 192.0.2.1", priority=1),
    "CAA flags": lambda: dns.make_record("a.nl", "CAA", "@", '256 issue "a.nl"'),
    "two CNAMEs": lambda: dns.add_records(
        "a.nl", [dns.make_record("a.nl", "CNAME", "www", v) for v in ("b.nl", "c.nl")]
    ),
    "phone without area": lambda: Details(phone="+31 0 1234567"),
    "blank state": lambda: Details(state=" "),
    "line break in vat": lambda: Details(vat="NL1\n"),
    "zone is a path": lambda: dns.delete_zone("../../domains/1"),
    "no records": lambda: dns.add_records("example.com", []),
    "A": lambda: dns.make_record("example.com", "A", "www", "2001:db8::1"),
    "AAAA": lambda: dns.make_record("example.com", "AAAA", "www", "192.0.2.1"),
    "CNAME": lambda: dns.make_record("example.com", "CNAME", "www", "https://example.net"),
    "TXT": lambda: dns.make_record("example.com", "TXT", "www", ""),
    "record type": lambda: dns.make_record("example.com", "A B", "www", "x"),
    "record name": lambda: dns.make_record("example.com", "A", "w w", "192.0.2.1"),
    "ttl": lambda: dns.make_record("example.com", "A", "www", "192.0.2.1", ttl=0),
    "priority": lambda: dns.make_record("example.com", "MX", "@", "mx.example.net", priority=-1),
    "no priority": lambda: dns.make_record("example.com", "MX", "@", "mx.example.net"),
    "email": lambda: Details(email="ann@localhost"),
    "email to verify": lambda: customers.restart_email_verification("ann"),
    "country": lambda: Details(country="Nederland"),
    "phone": lambda: Details(phone="0201234567"),
    "misspelled field": lambda: domains.update_domain(DOMAIN, {"auto_renw": "on"}),
    "text for a flag": lambda: domains.update_domain(DOMAIN, {"is_locked": "ture"}),
    "empty owner": lambda: domains.update_domain(DOMAIN, {"owner_handle": ""}),
    "autorenew field": lambda: domains.update_domain(DOMAIN, {"autorenew": "yes"}),
    "empty nameservers field": lambda: domains.update_domain(DOMAIN, {"name_servers": []}),
    "empty group setting": lambda: Settings(owner="XX1", ns_group=""),
    "empty code to retry": lambda: domains.try_again_last_operation(DOMAIN, ""),
    "MX to an address": lambda: dns.make_record("a.nl", "MX", "@", "192.0.2.1", priority=1),
    "NS to a wildcard": lambda: dns.make_record("a.nl", "NS", "@", "*.example.net"),
    "CNAME at the zone": lambda: dns.make_record("a.nl", "CNAME", "@", "example.net"),
    "SRV value": lambda: dns.make_record("a.nl", "SRV", "_sip._tcp", "hello", priority=1),
    "SRV without priority": lambda: dns.make_record("a.nl", "SRV", "_sip._tcp", "1 1 b.nl"),
    "CAA value": lambda: dns.make_record("a.nl", "CAA", "@", "letsencrypt.org"),
    "A with priority": lambda: dns.make_record("a.nl", "A", "@", "192.0.2.1", priority=1),
    "unknown type": lambda: dns.make_record("a.nl", "AAA", "@", "192.0.2.1"),
    "local address": lambda: dns.make_record("a.nl", "AAAA", "@", "fe80::1%eth0"),
    "line break": lambda: dns.make_record("a.nl", "TXT", "@", "one\ntwo"),
    "outside the zone": lambda: dns.make_record("a.nl", "A", "www.b.nl.", "192.0.2.1"),
    "empty record name": lambda: dns.make_record("a.nl", "A", "", "192.0.2.1"),
    "replace by nothing": lambda: dns.replace_records("a.nl", [], []),
    "email with space": lambda: Details(email="ann@example.com "),
    "blank city": lambda: Details(city=" "),
    "delete without handle": lambda: customers.delete_customer(Customer("", "", "", "", {})),
    "empty group for the API": lambda: api.dns.delete_group(""),
    "no name": lambda: customers.create_customer("", "Lee", DETAILS),
    "no address": lambda: customers.create_customer("Ann", "Lee", Details(email="a@example.com")),
    "nothing to update": lambda: customers.update_customer(
        Customer("XX1", "", "", "", {}), Details()
    ),
}


@pytest.mark.parametrize("make", WRONG.values(), ids=WRONG.keys())
def test_wrong_input(make: Callable[[], object]) -> None:
    with pytest.raises(InvalidInputError):
        make()


@pytest.mark.parametrize(
    "text",
    [
        "", "example", "my shop.nl", "https://example.nl/x", "-a.nl", "a-.nl", "a..nl", "a_b.nl",
        "../domains/1", "192.0.2.1", f"{'a' * 64}.nl", "straße.de",
    ],
)  # fmt: skip
def test_not_a_domain(text: str) -> None:
    with pytest.raises(InvalidInputError):
        domains.parse_domain(text)


def test_other_letters_get_the_form_the_api_answers_with() -> None:
    assert str(domains.parse_domain("München.de")) == "xn--mnchen-3ya.de"
    assert domains.parse_domain("xn--mnchen-3ya.de") == domains.parse_domain("münchen.de")


@pytest.mark.parametrize(
    ("record_type", "name", "value", "priority"),
    [
        ("A", "*", "192.0.2.1", None),
        ("AAAA", "*.dev", "2001:db8::1", None),
        ("CNAME", "s1._domainkey", "s1._domainkey.example.net", None),
        ("MX", "@", ".", 0),
        ("SRV", "_sip._tcp", "5 5060 sip.example.net", 10),
        ("CAA", "@", '0 issue "letsencrypt.org"', None),
    ],
)
def test_unusual_but_right_records(
    record_type: str, name: str, value: str, priority: int | None
) -> None:
    record = dns.make_record("example.com", record_type, name, value, priority=priority)
    assert record.value == value


def test_new_contact() -> None:
    body = customers.create_customer("Ann", "Lee", DETAILS).body
    assert body is not None
    assert isinstance(body["address"], dict)
    assert body["address"]["country"] == "NL"


@pytest.mark.parametrize(
    "path",
    ["customers/../domains/1", "dns/zones/%2e%2e/x", "./domains", "customers/", "domains/7#/x"],
)
def test_path_to_another_object(api: FakeApi, client: Client, path: str) -> None:
    with pytest.raises(InvalidInputError, match="not an API path"):
        client.apply(Change("DELETE", path))
    with pytest.raises(InvalidInputError, match="not an API path"):
        client.get(path)
    assert api.writes == []


def test_misspelled_extra_data() -> None:
    assert additional_data.problems([], {"legal_tpye": "CCT"}) == [
        "legal_tpye is not a field of the API"
    ]
    assert additional_data.problems([], {"legal_type": "CCT"}) == []


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"id": 1, "period": "two"}, "period: expected <whole number>"),
        ({"id": True}, "id: expected <whole number>"),
    ],
)
def test_wrong_type_for_an_operation(
    client: Client, values: dict[str, object], message: str
) -> None:
    with pytest.raises(InvalidInputError, match=message):
        operations.call(client, api.domains.renew_domain, values)


@pytest.mark.parametrize(
    ("servers", "message"),
    [
        ("ns1.example.net", "name_servers: expected a list"),
        (["ns1.example.net"], r"name_servers\[0\]: expected an object"),
        ([{"nmae": "x"}], r"no field name_servers\[0\]\.nmae"),
        ([{"name": 1}], r"name_servers\[0\]\.name: expected <text>"),
    ],
)
def test_wrong_type_deep_inside(client: Client, servers: object, message: str) -> None:
    with pytest.raises(InvalidInputError, match=message):
        operations.call(client, api.dns.create_group, {"name_servers": servers, "ns_group": "a"})


def test_infinite_amount(client: Client) -> None:
    values = {"id": 1, "accept_update_fee": float("nan")}
    with pytest.raises(InvalidInputError, match="accept_update_fee"):
        operations.call(client, api.domains.update_domain, values)


def test_private_whois_through_the_general_function() -> None:
    not_allowed = replace(DOMAIN, is_private_whois_allowed=False)
    with pytest.raises(InvalidInputError, match="no private WHOIS"):
        domains.update_domain(not_allowed, {"is_private_whois_enabled": True})


@pytest.mark.parametrize("pattern", ["s2s.com", "my shop", "-?", ""])
def test_pattern_that_is_no_name(pattern: str) -> None:
    with pytest.raises(InvalidInputError):
        search.expand(pattern)


def test_more_names_when_more_checks_are_allowed() -> None:
    with pytest.raises(search.TooManyChecksError):
        search.expand("a**")
    assert len(search.expand("a**", max_names=2000)) == 36 * 36


@pytest.mark.parametrize(
    "settings",
    [
        {"api_url": "api.example"},
        {"api_url": "http://api.example.com"},
        {"ip": "nonsense"},
    ],
)
def test_wrong_settings(settings: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Config("user", "secret", **settings)  # type: ignore[arg-type]


def test_credentials_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "OPENPROVIDER_USERNAME",
        "OPENPROVIDER_PASSWORD",
        "OPENPROVIDER_IP",
        "OPENPROVIDER_API",
    ):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "credentials"
    path.write_text(
        "# comment\nexport OPENPROVIDER_USERNAME='ann'\nOPENPROVIDER_PASSWORD=ends-with-quote\"\n"
    )
    config = load_config(path)
    assert (config.username, config.password) == ("ann", 'ends-with-quote"')


@pytest.mark.parametrize(
    ("text", "name"), [("li", "li"), (".CO.UK", "co.uk"), ("рф", "xn--p1ai"), (" li ", "li")]
)
def test_extension(text: str, name: str) -> None:
    assert extension(text) == name


@pytest.mark.parametrize("text", ["", ".", "..", "li?a=b", "li/x", "a..b", "l\x1bi", "l\\i", "*"])
def test_not_an_extension(client: Client, api: FakeApi, text: str) -> None:
    for ask in (
        lambda: tlds.get_tld(client, text),
        lambda: tlds.list_tlds(client, [text]),
        lambda: additional_data.get_additional_data(client, text),
        lambda: additional_data.get_customer_additional_data(client, text),
        lambda: search.search(client, ["a"], search.Criteria(tlds=(text,))),
    ):
        with pytest.raises(InvalidInputError):
            ask()
    assert api.logins == 0


@pytest.mark.parametrize(
    "path",
    [
        "a\x00",
        "a\x7f",
        "a\r\nb",
        "a/é",
        "a?x=é",
        "a\\..\\b",
        "a/%0d%0aX",
        "a/%00",
        "a/%2e%2e",
        "a#b",
    ],
)
def test_not_an_api_path(path: str) -> None:
    with pytest.raises(InvalidInputError):
        api_path(path)


@pytest.mark.parametrize("path", ["domains?q=a%20b&x=[1]", "dns/nameservers/groups/my%20group"])
def test_api_path(path: str) -> None:
    assert api_path(path) == path


ARABIC_FIVE = "\N{ARABIC-INDIC DIGIT FIVE}"
CONTROL = "x\x1b[2J"
FULL = Details(
    email="a@b.nl", phone="+31 20 1234", street="s", number="1", zipcode="1", city="c", country="NL"
)


@pytest.mark.parametrize(
    "make",
    [
        lambda: Details(email=f"{CONTROL}@example.com"),
        lambda: Details(comments=CONTROL),
        lambda: Details(phone=f"+31 20 {ARABIC_FIVE}"),
        lambda: customers.create_customer("a", "b", FULL, CONTROL),
        lambda: dns.create_zone("example.com", CONTROL),
        lambda: dns.create_zone("example.com", ""),
        lambda: dns.make_record(
            "example.com", "SRV", "_a._tcp", f"{ARABIC_FIVE} 5 a.example.com", priority=1
        ),
        lambda: Settings(owner="XX1", additional_data={"a": CONTROL}),
        lambda: Settings(owner="XX1", additional_data={CONTROL: "a"}),
    ],
)
def test_odd_characters(make: Callable[[], object]) -> None:
    with pytest.raises(InvalidInputError):
        make()


def test_comments_may_have_several_lines() -> None:
    assert Details(comments="one\n\ttwo\n").comments == "one\n\ttwo\n"


@pytest.mark.parametrize("amount", [float("nan"), float("inf"), -1, True, "5"])
def test_not_a_price(amount: object) -> None:
    with pytest.raises(UnexpectedResponseError):
        parse_price({"reseller": {"price": amount, "currency": "EUR"}})


@pytest.mark.parametrize("text", ["21%", "NaN", "Infinity", "1,5"])
def test_not_a_number(text: str) -> None:
    with pytest.raises(UnexpectedResponseError):
        get_decimal({"balance": text}, "balance")


def test_an_extension_is_sold_for_at_least_a_year(client: Client, api: FakeApi) -> None:
    api.tlds = [tld("aa", 1, 1, min_years=0)]
    with pytest.raises(UnexpectedResponseError):
        tlds.list_tlds(client)


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("xn--caf-dma.nl", "café.nl"),
        ("example.nl", "example.nl"),
        ("xn--strae-oqa.de", "xn--strae-oqa.de"),  # ß: Python would read it as "ss"
        ("xn--99999999.nl", "xn--99999999.nl"),
        ("café.nl", "café.nl"),
    ],
)
def test_name_as_people_write_it(name: str, shown: str) -> None:
    assert domains.to_unicode(name) == shown
