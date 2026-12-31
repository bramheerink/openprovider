import pytest
from conftest import FakeApi

from openprovider import Client, InvalidInputError, NotFoundError, dns
from openprovider._json import JsonObject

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


def test_removal_leaves_out_what_the_api_trips_over() -> None:
    assert dns.removal(TXT, "example.com") == {"type": "TXT", "name": "", "value": '"hello"'}
    # for these types priority 0 has a meaning
    assert dns.removal(MX, "example.com")["prio"] == 0


def test_find_ignores_quotes_and_case(api: FakeApi, client: Client) -> None:
    api.records = [TXT, MX]
    assert dns.find_records(client, "Example.com", "txt", "@", "hello") == [TXT]
    assert dns.find_records(client, "example.com", "TXT", "@", "other") == []


def test_replace_without_old_records_only_adds() -> None:
    new = dns.make_record("example.com", "a", "www", "192.0.2.1")
    assert dns.replace_records("example.com", [], [new]).body == {
        "name": "example.com",
        "records": {"add": [new]},
    }


def test_removing_nothing_is_an_error() -> None:
    with pytest.raises(NotFoundError):
        dns.remove_records("example.com", [])


def test_other_letters_in_names(api: FakeApi, client: Client) -> None:
    old: JsonObject = {"type": "A", "name": "xn--caf-dma.example.com", "value": "192.0.2.1"}
    api.records = [old]
    assert dns.find_records(client, "example.com", "A", "Café") == [old]
    for name in ("@", "münchen.de", "xn--mnchen-3ya.de."):
        assert dns.make_record("münchen.de", "A", name, "192.0.2.1")["name"] == ""
    assert dns.make_record("münchen.de", "A", "www.münchen.de", "192.0.2.1")["name"] == "www"


def test_empty_name_does_not_find_the_zone_itself(api: FakeApi, client: Client) -> None:
    api.records = [TXT]
    with pytest.raises(InvalidInputError, match="use @"):
        dns.find_records(client, "example.com", "TXT", "")


def test_find_host_in_another_spelling(api: FakeApi, client: Client) -> None:
    api.records = [MX]
    assert dns.find_records(client, "example.com", "MX", "@", "MX.Test.") == [MX]


def test_replace_leaves_equal_records_alone() -> None:
    stays, goes = ({**MX, "value": v, "prio": 10} for v in ("mx1.test", "mx2.test"))
    new = [
        dns.make_record("example.com", "MX", "@", v, ttl=900, priority=10)
        for v in ("mx1.test", "mx3.test", "mx3.test")
    ]
    assert dns.difference("example.com", [stays, goes], new) == ([goes], [new[1]])
    body = dns.replace_records("example.com", [stays, goes], new).body
    assert body == {
        "name": "example.com",
        "records": {"remove": [dns.removal(goes, "example.com")], "add": [new[1]]},
    }
    with pytest.raises(InvalidInputError, match="nothing to change"):
        dns.replace_records("example.com", [stays], new[:1])
