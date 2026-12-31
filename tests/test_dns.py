import pytest
from conftest import FakeApi

from openprovider import Client, NotFoundError, dns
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
