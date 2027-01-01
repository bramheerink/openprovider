"""The generated functions send what the specification says."""

import inspect
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from openprovider import (
    Change,
    Client,
    additional_data,
    api,
    contracts,
    customers,
    dns,
    domains,
    operations,
    tlds,
)
from openprovider._json import JsonObject

SPECIFIED = (Path(__file__).parent / "operations.txt").read_text().splitlines()


class RecordingClient(Client):
    """Notes requests instead of sending them."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, object, object]] = []

    def call(
        self,
        method: str,
        path: str,
        params: object = None,
        body: object = None,
        *,
        timeout: float = 60,
    ) -> object:
        self.requests.append((method, path, params, body))
        return None


@pytest.fixture
def recorder() -> RecordingClient:
    return RecordingClient()


def send(client: RecordingClient, function: Callable[..., object], **values: object) -> None:
    result = operations.call(client, function, values)
    if isinstance(result, Change):
        client.apply(result)


def test_every_specified_operation_is_sent_by_one_function(recorder: RecordingClient) -> None:
    for function in operations.all_operations().values():
        required = {
            name: 7 if p.annotation is int else "x"
            for name, p in operations.fields(function).items()
            if p.default is p.empty
        }
        send(recorder, function, **required)
    sent = sorted(f"{method} {path}" for method, path, _, _ in recorder.requests)
    filled_in = sorted(
        re.sub(r"\{\w+\}", lambda m: "7" if m[0] in INTEGERS else "x", line) for line in SPECIFIED
    )
    assert sent == filled_in


INTEGERS = {"{id}", "{key_id}"}


def test_fields_left_out_are_not_sent(recorder: RecordingClient) -> None:
    send(recorder, api.customers.update_customer, handle="XX1", vat="NL1", comments="")
    assert recorder.requests == [("PUT", "customers/XX1", None, {"vat": "NL1", "comments": ""})]


def test_dotted_query_fields(recorder: RecordingClient) -> None:
    send(recorder, api.domains.get_price, domain_name="a", domain_extension="nl", period=1)
    params = {"domain.name": "a", "domain.extension": "nl", "period": 1}
    assert recorder.requests == [("GET", "domains/prices", params, None)]


def test_delete_sends_its_fields_in_the_query(recorder: RecordingClient) -> None:
    send(recorder, api.domains.delete_domain, id=7, force_delete=True)
    assert recorder.requests == [("DELETE", "domains/7", {"force_delete": True}, None)]


def test_path_values_are_escaped(recorder: RecordingClient) -> None:
    send(recorder, api.dns.get_group, ns_group="a/b c")
    assert recorder.requests[0][1] == "dns/nameservers/groups/a%2Fb%20c"


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("name", "007", "007"),
        ("limit", "5", 5),
        ("sensitive", "true", True),
        ("tlds", "nl,be", ["nl", "be"]),
        ("tlds", '["nl"]', ["nl"]),
    ],
)
def test_parse_value(name: str, text: str, expected: object) -> None:
    assert operations.parse_value(api.domains.suggest_name_domain, name, text) == expected


def test_invalid_values() -> None:
    suggest = api.domains.suggest_name_domain
    with pytest.raises(ValueError, match="expected int"):
        operations.parse_value(suggest, "limit", "many")
    with pytest.raises(ValueError, match="no field 'nme'; there are: "):
        operations.parse_value(suggest, "nme", "x")
    with pytest.raises(ValueError, match="missing: handle"):
        operations.call(RecordingClient(), api.customers.get_customer, {})
    with pytest.raises(ValueError, match="expected name=value"):
        operations.split_value("name")


def test_list_and_object_results() -> None:
    class Answering(RecordingClient):
        def call(
            self,
            method: str,
            path: str,
            params: object = None,
            body: object = None,
            *,
            timeout: float = 60,
        ) -> object:
            return answer

    answer: object = [{"name": "es_annex_acceptance"}]
    assert api.domains.get_additional_data(Answering()) == answer
    result: JsonObject = {"balance": 5}
    answer = result
    assert api.resellers.get_reseller(Answering()) == result


# Functions for which the API has no operation of its own.
HELPERS = {
    "additional_data.problems",
    "contracts.list_contracts",
    "customers.parse_phone",
    "dns.add_records",
    "dns.difference",
    "dns.find_records",
    "dns.make_record",
    "dns.relative_name",
    "dns.remove_records",
    "dns.signed_domains",
    "dns.cname_conflict",
    "dns.replace_records",
    "dns.zone_name",
    "domains.get_domain_details",
    "domains.get_quote",
    "domains.parse_domain",
    "domains.set_autorenew",
    "domains.set_lock",
    "domains.nameserver_difference",
    "domains.nameservers_in",
    "domains.parse_nameserver",
    "domains.set_nameservers",
    "domains.set_private_whois",
    "domains.to_unicode",
    "tlds.cached_names",
    "tlds.is_price_list_cached",
}


def test_functions_are_called_what_the_api_calls_them() -> None:
    operation_names = {name.partition(".")[2] for name in operations.all_operations()}
    own_names = {
        f"{module.__name__.rpartition('.')[2]}.{name}"
        for module in (additional_data, contracts, customers, dns, domains, tlds)
        for name, function in inspect.getmembers(module, inspect.isfunction)
        if function.__module__ == module.__name__
        and not name.startswith("_")
        and name not in operation_names
    }
    assert own_names == HELPERS


def test_every_operation_has_a_template() -> None:
    for function in operations.all_operations().values():
        assert operations.template(function).keys() == operations.fields(function).keys()


def test_template_writes_out_nested_fields() -> None:
    template = operations.template(api.dns.create_group)
    assert template == {
        "name_servers": [
            {"id": "<whole number>", "ip": "<text>", "ip6": "<text>", "name": "<text>"}
            | {"seq_nr": "<whole number>"}
        ],
        "ns_group": "<text>",
    }


def test_template_must_be_filled_in(recorder: RecordingClient) -> None:
    template = operations.template(api.dns.create_group)
    with pytest.raises(ValueError, match="placeholders in: name_servers"):
        operations.call(recorder, api.dns.create_group, {**template, "ns_group": "mine"})
    assert recorder.requests == []
