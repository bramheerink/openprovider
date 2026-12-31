import pytest
from conftest import FakeApi

from openprovider import Client, DnssecError, InvalidInputError, NotFoundError, dns
from openprovider._json import JsonObject
from openprovider.dns import Record

TXT: JsonObject = {"type": "TXT", "name": "example.com", "value": '"hello"', "ttl": 900, "prio": 0}
MX: JsonObject = {"type": "MX", "name": "example.com", "value": "mx.test", "ttl": 900, "prio": 0}


@pytest.mark.parametrize("name", ["@", "", "example.com", "Example.com."])
def test_names_of_the_zone_itself(name: str) -> None:
    assert dns.relative_name(name, "example.com") == ""


@pytest.mark.parametrize("name", ["www", "www.example.com", "WWW.example.com."])
def test_names_in_the_zone(name: str) -> None:
    assert dns.relative_name(name, "example.com") == "www"


def test_similar_zone_is_not_stripped() -> None:
    assert dns.relative_name("www.myexample.com", "example.com") == "www.myexample.com"


def test_removal_leaves_out_what_the_api_trips_over(api: FakeApi, client: Client) -> None:
    api.records = [TXT, MX]
    change = dns.remove_records("example.com", dns.list_zone_records(client, "example.com"))
    assert change.body == {
        "name": "example.com",
        "records": {
            "remove": [
                {"type": "TXT", "name": "", "value": '"hello"'},
                # for this type priority 0 has a meaning
                {"type": "MX", "name": "", "value": "mx.test", "prio": 0},
            ]
        },
    }


def test_records_made_by_hand_are_checked_too() -> None:
    assert dns.add_records("example.com", [Record("A", "www", "192.0.2.1", 60)]).body == {
        "name": "example.com",
        "records": {"add": [{"type": "A", "name": "www", "value": "192.0.2.1", "ttl": 60}]},
    }
    with pytest.raises(InvalidInputError, match="not an IPv4 address"):
        dns.add_records("example.com", [Record("A", "www", "hello")])


def test_find_ignores_quotes_and_case(api: FakeApi, client: Client) -> None:
    api.records = [TXT, MX]
    assert [r.raw for r in dns.find_records(client, "Example.com", "txt", "@", "hello")] == [TXT]
    assert dns.find_records(client, "example.com", "TXT", "@", "other") == []


def test_replace_without_old_records_only_adds() -> None:
    new = dns.make_record("example.com", "a", "www", "192.0.2.1")
    assert dns.replace_records("example.com", [], [new]).body == {
        "name": "example.com",
        "records": {"add": [{"type": "A", "name": "www", "value": "192.0.2.1", "ttl": 3600}]},
    }


def test_removing_nothing_is_an_error() -> None:
    with pytest.raises(NotFoundError):
        dns.remove_records("example.com", [])


def test_other_letters_in_names(api: FakeApi, client: Client) -> None:
    old: JsonObject = {"type": "A", "name": "xn--caf-dma.example.com", "value": "192.0.2.1"}
    api.records = [old]
    assert [r.raw for r in dns.find_records(client, "example.com", "A", "Café")] == [old]
    for name in ("@", "münchen.de", "xn--mnchen-3ya.de."):
        assert dns.make_record("münchen.de", "A", name, "192.0.2.1").name == ""
    assert dns.make_record("münchen.de", "A", "www.münchen.de", "192.0.2.1").name == "www"


def test_empty_name_does_not_find_the_zone_itself(api: FakeApi, client: Client) -> None:
    api.records = [TXT]
    with pytest.raises(InvalidInputError, match="use @"):
        dns.find_records(client, "example.com", "TXT", "")


def test_find_host_in_another_spelling(api: FakeApi, client: Client) -> None:
    api.records = [MX]
    assert [r.raw for r in dns.find_records(client, "example.com", "MX", "@", "MX.Test.")] == [MX]


def test_srv_host_in_another_spelling() -> None:
    record = dns.make_record("example.com", "SRV", "_a._tcp", "5 80 Sip.Example.com.", priority=1)
    assert record.value == "5 80 sip.example.com"
    assert record.has_value("5 80 SIP.example.com.")
    assert not record.has_value("5 81 sip.example.com")
    none = dns.make_record("example.com", "SRV", "_a._tcp", "0 0 .", priority=0)
    assert none.value == "0 0 ."


@pytest.mark.parametrize("value", ["k" * 600, '"v=spf1 -all"', '"part one" "part two"', 'say "hi"'])
def test_text_is_sent_as_given(value: str) -> None:
    assert dns.make_record("example.com", "TXT", "@", value).value == value


@pytest.mark.parametrize("value", ['"v=spf1 -all', 'v=spf1 -all"', '"a" "b', '"'])
def test_text_with_a_missing_quote(value: str) -> None:
    with pytest.raises(InvalidInputError, match="quote is missing"):
        dns.make_record("example.com", "TXT", "@", value)


def test_find_ipv6_address_in_another_spelling(api: FakeApi, client: Client) -> None:
    api.records = [{"type": "AAAA", "name": "www.example.com", "value": "2001:db8::1"}]
    assert len(dns.find_records(client, "example.com", "AAAA", "www", "2001:DB8:0::1")) == 1


def test_replace_leaves_equal_records_alone() -> None:
    stays, goes = (Record("MX", "", v, 900, 10) for v in ("mx1.test", "mx2.test"))
    new = [
        dns.make_record("example.com", "MX", "@", v, ttl=900, priority=10)
        for v in ("MX1.test.", "mx3.test", "mx3.test")
    ]
    assert dns.difference([stays, goes], new) == ([goes], [new[1]])
    assert dns.replace_records("example.com", [stays, goes], new).body == {
        "name": "example.com",
        "records": {
            "remove": [{"type": "MX", "name": "", "value": "mx2.test", "prio": 10}],
            "add": [{"type": "MX", "name": "", "value": "mx3.test", "ttl": 900, "prio": 10}],
        },
    }
    with pytest.raises(InvalidInputError, match="nothing to change"):
        dns.replace_records("example.com", [stays], new[:1])


def test_another_ttl_is_a_change() -> None:
    old, new = Record("A", "", "192.0.2.1", 900), Record("A", "", "192.0.2.1", 60)
    assert dns.difference([old], [new]) == ([old], [new])


def test_group_with_a_signed_domain(api: FakeApi, client: Client) -> None:
    def domain(name: str, group: str, *, signed: bool) -> dict[str, object]:
        parts = {"name": name, "extension": "com"}
        return {"id": 1, "domain": parts, "ns_group": group, "is_dnssec_enabled": signed}

    api.lists["/domains"] = [domain("a", "mine", signed=False), domain("b", "other", signed=True)]
    names = ["ns1.other.net", "ns2.other.net"]
    client.apply(dns.update_group("mine", names))
    api.lists["/domains"].append(domain("c", "mine", signed=True))
    with pytest.raises(DnssecError, match=r"c\.com"):
        client.apply(dns.update_group("mine", names))
    assert len(api.writes) == 1
    client.apply(dns.update_group("mine", names, accept_dnssec=True))
    assert len(api.writes) == 2
