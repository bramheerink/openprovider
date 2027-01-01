"""Every openprovider command, from arguments through the library to HTTP and back.

Add a command or a public library function without a case here and the last tests fail.
"""

import argparse
import inspect
import io
import json
import shlex
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import FrameType, ModuleType
from typing import NamedTuple

import pytest
from conftest import FakeApi, tld

from openprovider import (
    additional_data,
    cli,
    customers,
    dns,
    domains,
    preflight,
    search,
    tlds,
)
from openprovider.cli.help import EXAMPLES
from openprovider.cli.parser import EXIT_USAGE, build_parser
from openprovider.config import KEYS

ZONE = "/dns/zones/example.com"
DOMAIN = "/domains/7"


class Read(NamedTuple):
    arguments: str
    output: str
    """Must appear in what the command prints."""


class Write(NamedTuple):
    arguments: str
    method: str
    path: str
    body: object


def zone_update(**records: object) -> dict[str, object]:
    return {"name": "example.com", "records": records}


NEW_A = {"type": "A", "name": "www", "value": "192.0.2.9", "ttl": 3600}
OLD_A = {"type": "A", "name": "www", "value": "192.0.2.1"}
OWNER = {f"{role}_handle": "XX1" for role in ("owner", "admin", "tech", "billing")}

READS = [
    Read("search s2s", "s2s.aa"),
    Read("check s2s.aa", "free"),
    Read("price s2s.aa", "renewal 5.00 EUR"),
    Read("requirements aa", "legal_type (required) Legal type"),
    Read("prices", ".aa"),
    Read("tld aa", "name: aa\n"),
    Read("domains", "example.com"),
    Read("domain example.com", "comments: details\n"),
    Read("domain example.com --json", '"comments": "details"'),
    Read("ns example.com", "ns1.example.net 192.0.2.53"),
    Read("privacy example.com", "example.com: off"),
    Read("authcode example.com", "s3cret"),
    Read("zones", "example.com"),
    Read("dns example.com", "192.0.2.1"),
    Read("nsgroups", "my-group"),
    Read("contacts", "Example BV"),
    Read("contact XX1", "address.city: Amsterdam\n"),
    Read("contact XX1 --json", '"handle": "XX1"'),
    Read("verifications", "example.com                         verified"),
    Read("contracts", "signed 2026-01-02"),
    Read("reseller", "balance: 12.5\n"),
    Read("login", ""),
    Read("api customers.get_customer handle=XX1", '"handle": "XX1"'),
    Read("raw GET customers/XX1", '"handle": "XX1"'),
]

WRITES = [
    Write(
        "register s2s.aa --owner XX1 --ns ns1.example.net ns2.example.net --data legal_type=CCT",
        "POST",
        "/domains",
        {
            "domain": {"name": "s2s", "extension": "aa"},
            "period": 1,
            **OWNER,
            "autorenew": "default",
            "additional_data": {"legal_type": "CCT"},
            "name_servers": [
                {"name": "ns1.example.net", "seq_nr": 0},
                {"name": "ns2.example.net", "seq_nr": 1},
            ],
        },
    ),
    Write(
        "transfer moved.aa --owner XX1 --auth-code - --data legal_type=CCT",
        "POST",
        "/domains/transfer",
        {
            "domain": {"name": "moved", "extension": "aa"},
            "auth_code": "c0de",
            **OWNER,
            "autorenew": "default",
            "additional_data": {"legal_type": "CCT"},
            "import_nameservers_from_registry": True,
        },
    ),
    Write("transfer-approve example.com", "POST", f"{DOMAIN}/transfer/approve", {"approve": 1}),
    Write("transfer-email example.com", "POST", f"{DOMAIN}/transfer/send-foa1", {}),
    Write(
        "trade example.com --owner XX1 --ns-group mine",
        "POST",
        "/domains/trade",
        {
            "domain": {"name": "example", "extension": "com"},
            "owner_handle": "XX1",
            "ns_group": "mine",
        },
    ),
    Write(
        "ns example.com ns1.example.com=192.0.2.1,2001:db8::1 ns2.example.net",
        "PUT",
        DOMAIN,
        {
            "name_servers": [
                {
                    "name": "ns1.example.com",
                    "seq_nr": 0,
                    "ip": "192.0.2.1",
                    "ip6": "2001:db8::1",
                },
                {"name": "ns2.example.net", "seq_nr": 1},
            ]
        },
    ),
    Write(
        "set example.com comments=hi is_locked=true",
        "PUT",
        DOMAIN,
        {"comments": "hi", "is_locked": True},
    ),
    Write("autorenew example.com on", "PUT", DOMAIN, {"autorenew": "on"}),
    Write("privacy example.com on", "PUT", DOMAIN, {"is_private_whois_enabled": True}),
    Write("zone-rm example.com", "DELETE", ZONE, None),
    Write(
        "nsgroup-add mine ns1.example.net ns2.example.net",
        "POST",
        "/dns/nameservers/groups",
        {
            "ns_group": "mine",
            "name_servers": [
                {"name": "ns1.example.net", "seq_nr": 0},
                {"name": "ns2.example.net", "seq_nr": 1},
            ],
        },
    ),
    Write(
        "nsgroup-set mine ns3.example.net ns4.example.net",
        "PUT",
        "/dns/nameservers/groups/mine",
        {
            "name_servers": [
                {"name": "ns3.example.net", "seq_nr": 0},
                {"name": "ns4.example.net", "seq_nr": 1},
            ]
        },
    ),
    Write("nsgroup-rm mine", "DELETE", "/dns/nameservers/groups/mine", None),
    Write("lock example.com off", "PUT", DOMAIN, {"is_locked": False}),
    Write("renew example.com --period 2", "POST", f"{DOMAIN}/renew", {"period": 2}),
    Write("delete example.com", "DELETE", DOMAIN, None),
    Write("restore example.com", "POST", f"{DOMAIN}/restore", {}),
    Write(
        "retry example.com --auth-code -",
        "POST",
        f"{DOMAIN}/last-operation/restart",
        {"auth_code": "c0de"},
    ),
    Write("authcode example.com --reset", "POST", f"{DOMAIN}/authcode/reset", {}),
    Write("dns-add example.com A www 192.0.2.9", "PUT", ZONE, zone_update(add=[NEW_A])),
    Write(
        "dns-set example.com A www 192.0.2.9",
        "PUT",
        ZONE,
        zone_update(remove=[OLD_A], add=[NEW_A | {"ttl": 900}]),
    ),
    Write("dns-rm example.com A www", "PUT", ZONE, zone_update(remove=[OLD_A])),
    Write(
        "zone-create example.org --template mail",
        "POST",
        "/dns/zones",
        {
            "domain": {"name": "example", "extension": "org"},
            "type": "master",
            "template_name": "mail",
        },
    ),
    Write(
        "contact-add --first-name Ann --last-name Lee --email ann@example.com"
        " --phone +31.20.1234567 --street Dam --number 1 --zipcode 1012JS --city Amsterdam"
        " --country nl",
        "POST",
        "/customers",
        {
            "name": {"first_name": "Ann", "last_name": "Lee"},
            "email": "ann@example.com",
            "phone": {
                "country_code": "+31",
                "area_code": "20",
                "subscriber_number": "1234567",
            },
            "address": {
                "street": "Dam",
                "number": "1",
                "zipcode": "1012JS",
                "city": "Amsterdam",
                "country": "NL",
            },
        },
    ),
    Write(
        "contact-set XX1 --city Utrecht",
        "PUT",
        "/customers/XX1",
        {"address": {"street": "Dam", "city": "Utrecht"}},
    ),
    Write("contact-rm XX1", "DELETE", "/customers/XX1", None),
    Write(
        "verify-email ann@example.com",
        "POST",
        "/customers/verifications/emails/restart",
        {"email": "ann@example.com"},
    ),
    Write('raw PUT domains/7 -d {"comments":"x"}', "PUT", DOMAIN, {"comments": "x"}),
]

CASES = [*[r.arguments for r in READS], *[w.arguments for w in WRITES]]

LIVE = [
    "check example.com",
    "price example.com",
    "tld com",
    "--json domains",
    "--json zones",
    "--json contacts",
    "nsgroups",
    "reseller",
    "raw GET domains -p limit=1",
]


@pytest.fixture
def account(api: FakeApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "user")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD", "secret")
    monkeypatch.setenv("OPENPROVIDER_API", api.url)
    domain: dict[str, object] = {
        "id": 7,
        "domain": {"name": "example", "extension": "com"},
        "is_private_whois_allowed": True,
        "expiration_date": "2027-12-30 23:59:59",
        "name_servers": [{"name": "ns1.example.net", "ip": "192.0.2.53"}],
    }
    customer: dict[str, object] = {"handle": "XX1", "company_name": "Example BV"}
    customer["address"] = {"street": "Dam", "city": "Amsterdam"}
    api.tlds = [tld("aa", 5, 5), tld("com", 5, 5)]
    api.taken = {"moved.aa"}
    api.records = [{"type": "A", "name": "www.example.com", "value": "192.0.2.1", "ttl": 900}]
    api.lists = {
        "/domains": [domain],
        "/customers": [customer],
        "/customers/verifications/emails/domains": [
            {"domain": "example.com", "status": "verified", "email": "ann@example.com"}
        ],
        "/dns/zones": [{"name": "example.com", "type": "master"}],
        "/dns/nameservers/groups": [{"ns_group": "my-group"}, {"ns_group": "mine"}],
    }
    api.objects = {
        "/tlds/aa": api.tlds[0],
        DOMAIN: {**domain, "comments": "details"},
        f"{DOMAIN}/authcode": {"auth_code": "s3cret"},
        "/customers/XX1": customer,
        "/resellers": {"balance": 12.5},
        "/resellers/settings": {
            "signed_contracts": [
                {
                    "type": "aa",
                    "title": ".aa",
                    "is_signed": True,
                    "sign_on_date": "2026-01-02 03:04",
                }
            ]
        },
        "/domains/additional-data": [
            {
                "name": "legal_type",
                "description": "Legal type",
                "required": True,
                "type": "select",
                "options": [{"value": "CCT", "description": "Canadian citizen"}],
            }
        ],
    }
    return api


def run_op(*arguments: str, stdin: str = "") -> str:
    """Run openprovider as its own process, without a terminal, and return standard output."""
    command = [sys.executable, "-m", "openprovider", *arguments]
    return subprocess.run(
        command, check=True, capture_output=True, text=True, input=stdin, timeout=60
    ).stdout


@pytest.mark.parametrize("case", READS, ids=[c.arguments for c in READS])
def test_read(account: FakeApi, case: Read) -> None:
    assert case.output in run_op(*case.arguments.split())
    assert account.writes == []


@pytest.mark.parametrize("case", WRITES, ids=[c.arguments for c in WRITES])
def test_write(account: FakeApi, case: Write) -> None:
    run_op(*case.arguments.split(), "-n", stdin="c0de\n")
    assert account.writes == []
    assert json.loads(run_op(*case.arguments.split(), "-y", "--json", stdin="c0de\n")) == {
        "success": True
    }
    assert account.writes == [(case.method, case.path, case.body)]


@pytest.mark.parametrize("case", READS, ids=[c.arguments for c in READS])
def test_json_output(account: FakeApi, case: Read) -> None:
    if case.arguments == "login":
        pytest.skip("prints only a message")
    json.loads(run_op(*case.arguments.split(), "--json"))
    json.loads(run_op("--json", *case.arguments.split()))


@pytest.mark.parametrize("command", ["check", "price"])
def test_names_from_standard_input(account: FakeApi, command: str) -> None:
    output = run_op(command, "-", stdin="a.aa\nb.aa c.aa\n")
    assert [line.split()[0].rstrip(":") for line in output.splitlines()] == ["a.aa", "b.aa", "c.aa"]


def test_api_lists_and_describes(account: FakeApi) -> None:
    listed = run_op("api", "tags")
    assert [line.split()[0] for line in listed.splitlines()] == [
        "tags.create_tag",
        "tags.delete_tag",
        "tags.list_tags",
    ]
    described = run_op("api", "customers.get_customer", "--describe")
    assert "handle=str" in described
    assert "GET customers/{handle}" in described


def test_api_takes_fields_from_arguments_and_standard_input(account: FakeApi) -> None:
    fields = json.dumps({"company_name": "Example BV", "address": {"city": "Utrecht"}})
    run_op("api", "customers.create_customer", "-", "locale=nl_NL", "-y", stdin=fields)
    body = {**json.loads(fields), "locale": "nl_NL"}
    assert account.writes == [("POST", "/customers", body)]


def test_auth_code_stays_out_of_messages(account: FakeApi) -> None:
    command = [sys.executable, "-m", "openprovider", "transfer", "moved.aa", "--owner", "XX1"]
    command += ["--data", "legal_type=CCT", "-y"]
    done = subprocess.run(
        [*command, "--auth-code", "-"], input="c0de\n", capture_output=True, text=True
    )
    [(_, _, body)] = account.writes
    assert isinstance(body, dict)
    assert body["auth_code"] == "c0de"
    assert "c0de" not in done.stdout + done.stderr
    refused = subprocess.run(command, input="", capture_output=True, text=True)
    assert "no auth code" in refused.stderr


def test_dry_run_shows_the_query(account: FakeApi) -> None:
    command = [sys.executable, "-m", "openprovider", "delete", "example.com", "-n"]
    done = subprocess.run([*command, "--skip-quarantine"], capture_output=True, text=True)
    assert "example.com: paid until 2027-12-30" in done.stderr
    assert "DELETE domains/7?skip_soft_quarantine=True" in done.stderr


@pytest.mark.parametrize(
    ("arguments", "cost"),
    [
        ("renew example.com --period 2", "cost: 10.00 EUR; "),
        ("autorenew example.com off", "cost: none"),
        ("api ssl.renew_order id=7", "cost: unknown"),
    ],
)
def test_dry_run_tells_the_cost(account: FakeApi, arguments: str, cost: str) -> None:
    command = [sys.executable, "-m", "openprovider", *arguments.split(), "--dry-run"]
    done = subprocess.run(command, check=True, capture_output=True, text=True)
    assert cost in done.stderr
    assert account.writes == []


def test_reader_that_stops_early(account: FakeApi) -> None:
    command = [sys.executable, "-m", "openprovider", "domains", "--json"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        assert process.stdout is not None and process.stderr is not None
        process.stdout.close()
        errors = process.stderr.read()
    assert (process.returncode, errors) == (cli.EXIT_BROKEN_PIPE, b"")


def test_failure_has_exit_status(account: FakeApi) -> None:
    with pytest.raises(subprocess.CalledProcessError) as e:
        run_op("domain", "missing.com", "--json")
    assert (e.value.returncode, e.value.stdout) == (cli.EXIT_ERROR, "")
    assert "domain not found" in e.value.stderr


def test_every_example_is_accepted() -> None:
    parser = build_parser()
    for command, example in EXAMPLES.items():
        program, *arguments = shlex.split(example.partition(" > ")[0])
        assert (program, arguments[0]) == ("openprovider", command)
        parser.parse_args(arguments)


def test_help_explains_format_and_gives_an_example() -> None:
    text = run_op("contact-add", "--help")
    assert '"+31 20 1234567"' in text
    assert EXAMPLES["contact-add"] in text


def test_help_explains_how_to_log_in() -> None:
    assert EXAMPLES["login"] in run_op("--help")
    text = run_op("login", "--help")
    assert [key for key in KEYS if key not in text] == ["OPENPROVIDER_API"]  # rarely needed


def test_wrong_arguments_show_how_it_should_be() -> None:
    with pytest.raises(subprocess.CalledProcessError) as e:
        run_op("register", "example.li")
    assert e.value.returncode == EXIT_USAGE
    assert "required: --owner" in e.value.stderr
    assert EXAMPLES["register"] in e.value.stderr


def test_every_command_has_a_case() -> None:
    [commands] = [a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction)]
    tested = {arguments.split()[0] for arguments in CASES}
    assert set(commands.choices) == tested


def test_commands_use_every_public_library_function(
    account: FakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: set[object] = set()

    def record(frame: FrameType, event: str, argument: object) -> None:
        if event == "call":
            called.add(frame.f_code)

    threading.setprofile_all_threads(record)
    try:
        for arguments in CASES:
            monkeypatch.setattr("sys.stdin", io.StringIO("c0de"))
            cli.main(["-y", *arguments.split()])
    finally:
        threading.setprofile_all_threads(None)
    called.add(tlds.cached_names.__code__)  # for the Tab key, see test_completion.py
    unused = [
        f"{module.__name__}.{name}"
        for module in (additional_data, customers, dns, domains, preflight, search, tlds)
        for name, function in public_functions(module)
        if function.__code__ not in called
    ]
    assert unused == []


def public_functions(module: ModuleType) -> list[tuple[str, Callable[..., object]]]:
    return [
        (name, function)
        for name, function in inspect.getmembers(module, inspect.isfunction)
        if function.__module__ == module.__name__ and not name.startswith("_")
    ]


@pytest.mark.live
@pytest.mark.parametrize("arguments", LIVE)
def test_live(arguments: str) -> None:
    assert run_op(*arguments.split()).strip()
