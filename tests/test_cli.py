import argparse
import io
import json
import logging

import pytest
from conftest import FakeApi, tld

from openprovider import Change, cli
from openprovider.cli.help import WARNINGS
from openprovider.cli.output import confirm, printable, show_object
from openprovider.cli.parser import build_parser
from openprovider.cli.stdin import read_auth_code


@pytest.fixture(autouse=True)
def environment(api: FakeApi, tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "user")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD", "secret")
    monkeypatch.setenv("OPENPROVIDER_API", api.url)
    api.objects["/domains/additional-data"] = []
    api.objects["/customers/XX1"] = {"handle": "XX1"}
    api.objects["/resellers"] = {"balance": 100}
    api.objects["/resellers/settings"] = {}
    api.lists["/dns/zones"] = [{"name": "example.com"}]
    api.records = [
        {"type": "TXT", "name": "example.com", "value": '"hello"', "ttl": 900, "prio": 0},
        {"type": "MX", "name": "example.com", "value": "mx1.test", "ttl": 900, "prio": 10},
        {"type": "MX", "name": "example.com", "value": "mx2.test", "ttl": 900, "prio": 20},
    ]


def test_search_output(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.tlds = [tld("aa", 0.99, 30), tld("bb", 9, 8)]
    cli.main(["search", "s2s", "--max-renew", "8,50"])
    assert capsys.readouterr().out.splitlines()[1:] == [
        "s2s.bb                          8.00 EUR       9.00 EUR"
    ]
    cli.main(["--json", "search", "s2s"])
    assert [r["domain"] for r in json.loads(capsys.readouterr().out)] == ["s2s.bb", "s2s.aa"]


def test_search_has_no_price_limit_of_its_own(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.tlds = [tld("aa", 392.82, 392.82)]
    cli.main(["search", "s2s", "--tld", "aa"])
    assert "s2s.aa" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("years", "question"),
    [
        (1, "Register s2s.aa (first year 5.00 EUR, renewal 8.00 EUR a year)? [y/N] "),
        (2, "Register s2s.aa (first year 2.50 EUR, renewal 4.00 EUR a year, min. 2 years)? [y/N] "),
    ],
)
def test_question_to_register_has_the_price(
    api: FakeApi,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    years: int,
    question: str,
) -> None:
    api.tlds = [tld("aa", 5, 8, min_years=years)]
    type_in(monkeypatch, "n\n")
    cli.main([*REGISTER, "--tld", "aa"])
    assert question in capsys.readouterr().err
    assert api.writes == []


def test_cheapest_renewal_is_easy_to_find(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    # The cheapest first year, in aa, has the most expensive renewal.
    api.tlds = [tld("aa", 0.99, 30), tld("bb", 9, 8), tld("cc", 9, 6)]
    api.taken = {"s1s.cc"}
    cli.main(["search", "s1s", "s2s"])
    assert capsys.readouterr().err.splitlines() == [
        "5 free, cheapest renewal first",
        "cheapest renewal: .cc 6.00 EUR (1 name), .bb 8.00 EUR (2 names), .aa 30.00 EUR (2 names)",
    ]
    cli.main(["search", "s1s", "s2s", "--limit", "2"])
    shown = capsys.readouterr()
    assert [line.split()[0] for line in shown.out.splitlines()[1:]] == ["s2s.cc", "s1s.bb"]
    assert shown.err.startswith("5 free, 2 shown, cheapest renewal first\n")
    cli.main(["search", "s1s", "s2s", "--limit", "2", "--names"])
    assert capsys.readouterr() == ("s2s.cc\ns1s.bb\n", "")
    cli.main(["search", "s1s", "s2s", "--limit", "1", "--json"])
    assert [r["domain"] for r in json.loads(capsys.readouterr().out)] == ["s2s.cc"]


@pytest.mark.parametrize("limit", ["0", "-1", "many"])
def test_impossible_limit(api: FakeApi, capsys: pytest.CaptureFixture[str], limit: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["search", "s2s", f"--limit={limit}"])
    assert "not a whole number above 0" in capsys.readouterr().err
    assert api.logins == 0


def test_only_the_free_names(
    api: FakeApi, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    api.tlds = [tld("aa", 5, 8), tld("bb", 5, 9)]
    api.taken = {"s1s.aa"}
    cli.main(["search", "s1s", "s2s", "--names"])
    assert capsys.readouterr() == ("s2s.aa\ns1s.bb\ns2s.bb\n", "")
    api.unanswered = {"s3s.bb"}
    monkeypatch.setattr("sys.stdin", io.StringIO("s1s.aa\ns2s.aa\ns3s.bb\n"))
    cli.main(["check", "-", "--names"])
    shown = capsys.readouterr()
    assert shown.out == "s2s.aa\n"
    assert "1 not checked" in shown.err


@pytest.mark.parametrize(
    "options",
    [
        ["search", "s2s", "--names", "--json"],
        ["check", "s2s.aa", "--names", "--json"],
        ["search", "s2s", "--names", "--register", "--owner", "XX1"],
    ],
)
def test_names_goes_with_no_other_output(
    api: FakeApi, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    with pytest.raises(SystemExit):
        cli.main(options)
    assert "--names" in capsys.readouterr().err
    assert api.logins == 0


CHEAPEST = "cheapest renewal: .aa 8.00 EUR (1 name), .bb 8.00 EUR (1 name)\n"


def test_search_shows_progress_on_a_terminal(
    api: FakeApi, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    api.tlds = [tld("aa", 5, 8), tld("bb", 5, 8)]
    api.taken = {"s1s.aa", "s1s.bb"}
    cli.main(["search", "s1s", "s2s"])
    assert capsys.readouterr().err == "2 free, cheapest renewal first\n" + CHEAPEST
    monkeypatch.setattr("sys.stderr.isatty", lambda: True)
    cli.main(["search", "s1s", "s2s"])
    shown = capsys.readouterr()
    assert "checked 0 of 4, 0 free" in shown.err
    # Answers come in any order; with two free of four, one is counted before the end.
    assert ", 1 free" in shown.err
    assert shown.err.endswith("\r\x1b[K2 free, cheapest renewal first\n" + CHEAPEST)
    assert "s2s.aa" not in shown.err
    assert shown.out.count("s2s.aa") == 1
    for option in ["--json", "--names"]:
        cli.main(["search", "s1s", "s2s", option])
        assert capsys.readouterr().err == ""


def test_search_tells_about_prices_only_when_it_fetches_the_whole_list(
    api: FakeApi, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    api.tlds = [tld("aa", 5, 8)]
    monkeypatch.setattr("sys.stderr.isatty", lambda: True)
    for options, is_told in [
        (["--tld", "aa"], False),
        ([], True),
        ([], False),  # cached by the search before it
        (["--refresh"], True),
        (["--refresh", "--tld", "aa"], False),
    ]:
        cli.main(["search", "s2s", *options])
        assert ("getting the prices" in capsys.readouterr().err) is is_told, options


def test_price_of_an_extension_and_of_a_name(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.tlds = [tld("aa", 5, 8), tld("co.aa", 6, 9)]
    cli.main(["price", "aa", ".CO.aa", "s2s.aa"])
    assert capsys.readouterr().out.splitlines() == [
        ".aa: renewal 8.00 EUR a year, first year 5.00 EUR",
        ".co.aa: renewal 9.00 EUR a year, first year 6.00 EUR",
        "s2s.aa: renewal 8.00 EUR a year, first year 5.00 EUR",
    ]
    with pytest.raises(SystemExit):
        cli.main(["price", "nosuch"])
    assert "no price for the extension .nosuch" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ("", "cc aa bb dd"),
        ("--sort tld", "aa bb cc dd"),
        ("--sort first-year", "bb dd aa cc"),
        ("--limit 2", "cc aa"),
        ("--max-renew 8", "cc aa"),
    ],
)
def test_price_list(
    api: FakeApi, capsys: pytest.CaptureFixture[str], options: str, expected: str
) -> None:
    api.tlds = [
        tld("aa", 10, 16, min_years=2),
        tld("bb", 1, 30),
        tld("cc", 9, 6),
        tld("dd", 2, None),
    ]
    cli.main(["prices", *options.split()])
    lines = capsys.readouterr().out.splitlines()[1:]
    assert [line.split()[0] for line in lines] == [f".{name}" for name in expected.split()]
    cli.main(["prices", "--json", *options.split()])
    assert [r["tld"] for r in json.loads(capsys.readouterr().out)] == expected.split()


def test_price_list_is_live_and_per_year(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.tlds = [tld("aa", 1, 1)]
    cli.main(["prices"])
    api.tlds = [tld("aa", 10, 16, min_years=2)]
    capsys.readouterr()
    cli.main(["prices"])
    shown = capsys.readouterr()
    assert shown.out.splitlines()[1].split() == [
        ".aa", "8.00", "EUR", "5.00", "EUR", "min.", "2", "years",
    ]  # fmt: skip
    assert shown.err == "1 of 1 extensions, sorted on renewal\n"


def test_remove_record_without_ttl(api: FakeApi) -> None:
    cli.main(["-y", "dns-rm", "example.com", "TXT", "@", "hello"])
    records = {"remove": [{"type": "TXT", "value": '"hello"', "name": ""}]}
    assert api.writes == [
        ("PUT", "/dns/zones/example.com", {"name": "example.com", "records": records})
    ]


def test_replace_records(api: FakeApi) -> None:
    cli.main(["-y", "dns-set", "example.com", "MX", "example.com", "new.test", "--prio", "5"])
    [(_, _, body)] = api.writes
    assert isinstance(body, dict)
    assert [r["value"] for r in body["records"]["remove"]] == ["mx1.test", "mx2.test"]
    assert body["records"]["add"] == [
        {"type": "MX", "name": "", "value": "new.test", "ttl": 900, "prio": 5}
    ]


def test_replace_with_ttl_0(api: FakeApi) -> None:
    api.records = [{"type": "A", "name": "example.com", "value": "192.0.2.7", "ttl": 0}]
    cli.main(["-y", "dns-set", "example.com", "A", "@", "192.0.2.8"])
    assert len(api.writes) == 1


def test_replace_keeps_the_ttl_unless_asked(api: FakeApi) -> None:
    api.records = [{"type": "A", "name": "example.com", "value": "192.0.2.7", "ttl": 900}]
    cli.main(["-y", "dns-set", "example.com", "A", "@", "192.0.2.7"])
    assert api.writes == []
    cli.main(["-y", "dns-set", "example.com", "A", "@", "192.0.2.7", "--ttl", "60"])
    assert len(api.writes) == 1


@pytest.mark.parametrize(
    "arguments",
    [
        ["dns-add", "example.com", "CNAME", "www", "a.test"],
        ["dns-set", "example.com", "CNAME", "www", "a.test"],
        ["dns-set", "example.com", "CNAME", "new", "a.test", "b.test"],
        ["dns-add", "example.com", "A", "alias", "192.0.2.1"],
    ],
)
def test_cname_stands_alone(
    api: FakeApi, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    api.lists["/dns/zones"] = [{"name": "example.com"}]
    api.records = [
        {"type": "A", "name": "www.example.com", "value": "192.0.2.7", "ttl": 900},
        {"type": "CNAME", "name": "alias.example.com", "value": "a.test", "ttl": 900},
    ]
    with pytest.raises(SystemExit):
        cli.main(["-y", *arguments])
    assert "must be the only record at" in capsys.readouterr().err
    assert api.writes == []


def test_cname_at_the_zone_itself_is_named(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.records = [{"type": "CNAME", "name": "example.com", "value": "a.test", "ttl": 900}]
    with pytest.raises(SystemExit):
        cli.main(["-y", "dns-set", "example.com", "A", "@", "192.0.2.1"])
    assert "must be the only record at @" in capsys.readouterr().err


def test_cname_can_be_replaced(api: FakeApi) -> None:
    api.records = [{"type": "CNAME", "name": "www.example.com", "value": "a.test", "ttl": 900}]
    cli.main(["-y", "dns-set", "example.com", "CNAME", "www", "b.test"])
    assert len(api.writes) == 1


def test_secrets_are_not_shown(
    api: FakeApi, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = '{"password": "hunter2", "nested": [{"auth_code": "hunter2"}]}'
    monkeypatch.setattr("sys.stdin", io.StringIO(data))
    cli.main(["-y", "raw", "POST", "contacts", "-d", "-"])
    assert "hunter2" not in "".join(capsys.readouterr())
    assert api.writes == [("POST", "/contacts", json.loads(data))]


def test_secrets_in_the_query_are_not_shown(capsys: pytest.CaptureFixture[str]) -> None:
    change = Change("POST", "tags?auth_code=hunter2&a=1", params={"password": "hunter2"})
    assert not confirm(argparse.Namespace(dry_run=True), change)
    assert "POST tags?auth_code=***&a=1&password=***\n" in capsys.readouterr().err


@pytest.mark.parametrize("number", ["NaN", "1e999"])
def test_number_that_is_not_json(
    api: FakeApi, capsys: pytest.CaptureFixture[str], number: str
) -> None:
    with pytest.raises(SystemExit):
        cli.main(["-y", "raw", "POST", "contacts", "-d", f'{{"id": {number}}}'])
    assert "cannot be sent as JSON" in capsys.readouterr().err


@pytest.mark.parametrize(
    "arguments",
    [
        ["transfer", "s2s.aa", "--owner", "XX1", "--auth-code", "hunter2"],
        ["trade", "s2s.aa", "--owner", "XX1", "--auth-code=hunter2"],
        ["retry", "s2s.aa", "--auth-code", "hunter2"],
        ["set", "s2s.aa", "auth_code=hunter2"],
        ["api", "contacts.create_contact", "password=hunter2"],
        ["api", "domains.create_domain", 'additional_data={"ftld_token": "hunter2"}'],
        ["raw", "POST", "contacts", "-d", '{"password": "hunter2"}'],
        ["raw", "POST", "contacts?password=hunter2"],
        ["raw", "GET", "contacts", "-p", "password=hunter2"],
    ],
)
def test_secrets_are_refused_as_arguments(
    api: FakeApi, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    with pytest.raises(SystemExit):
        cli.main(["-y", *arguments])
    error = capsys.readouterr().err
    assert "a secret in the arguments stays in your shell history" in error
    assert "hunter2" not in error
    assert (api.logins, api.writes) == (0, [])


def test_auth_code_is_asked_for_in_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO())
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda _: " c0de ")
    assert [read_auth_code(value) for value in (None, "-")] == ["c0de", "c0de"]


def test_trying_a_transfer_needs_no_code(
    api: FakeApi, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO())
    api.tlds = [tld("aa", 5, 5)]
    api.taken = {"s2s.aa"}
    api.lists["/domains"] = []
    api.objects["/customers/XX1"] = {}
    api.objects["/domains/additional-data"] = []
    api.objects["/resellers/settings"] = {}
    cli.main(["transfer", "s2s.aa", "--owner", "XX1", "--dry-run"])
    assert '"auth_code": "***"' in capsys.readouterr().err


@pytest.mark.parametrize(
    "arguments",
    [
        ["dns-rm", "example.com", "MX", "@"],  # ambiguous, even with -y
        ["dns-rm", "example.com", "A", "@"],  # nothing to remove
        ["check", "nodot"],
    ],
)
def test_refusals(api: FakeApi, arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["-y", *arguments])
    assert e.value.code == cli.EXIT_ERROR
    assert api.writes == []


def test_nothing_is_sent_without_consent(api: FakeApi, monkeypatch: pytest.MonkeyPatch) -> None:
    api.tlds = [tld("aa", 5, 5)]
    register = ["register", "s2s.aa", "--owner", "XX1"]
    cli.main(["-n", *register])
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit):
        cli.main(register)
    assert api.writes == []


def test_register_checks_renewal_price(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.tlds = [tld("aa", 0.99, 30)]
    register = ["-y", "register", "s2s.aa", "--owner", "XX1", "--max-renew"]
    with pytest.raises(SystemExit):
        cli.main([*register, "10"])
    assert api.writes == []
    assert "FAILED  renewal: 30.00 EUR a year, above 10" in capsys.readouterr().err
    cli.main([*register, "30"])
    assert [(m, p) for m, p, _ in api.writes] == [("POST", "/domains")]


def test_check_output(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.tlds = [tld("aa", 5, 5)]
    cli.main(["check", "s2s.aa"])
    assert capsys.readouterr().out.split() == ["s2s.aa", "free", "5.00", "EUR"]


def test_check_with_timeout(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.tlds = [tld("aa", 5, 5)]
    api.slow = {"slow.aa"}
    cli.main(["check", "s2s.aa", "slow.aa", "--timeout", "0.5"])
    assert [line.split()[:2] for line in capsys.readouterr().out.splitlines()] == [
        ["s2s.aa", "free"],
        ["slow.aa", "unknown"],
    ]


def test_options_given_more_than_once_add_up(api: FakeApi) -> None:
    api.tlds = [tld("aa", 5, 5)]
    api.objects["/domains/additional-data"] = [{"name": "legal_type"}, {"name": "trademark"}]
    cli.main(
        [
            "-y",
            "register",
            "s2s.aa",
            "--owner",
            "XX1",
            "--ns",
            "ns1.test.nl",
            "--ns",
            "ns2.test.nl",
            "--data",
            "legal_type=CCT",
            "--data",
            "trademark=1",
        ]
    )
    [(_, _, body)] = api.writes
    assert isinstance(body, dict)
    assert [n["name"] for n in body["name_servers"]] == ["ns1.test.nl", "ns2.test.nl"]
    assert body["additional_data"] == {"legal_type": "CCT", "trademark": "1"}


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("set example.com auto_renw=yes", "no field 'auto_renw'"),
        ("set example.com is_locked=ture", "is_locked: expected bool"),
        ("set example.com comments=a comments=b", "comments is given twice"),
        ("api dns.delete_group ns_group=", "not an API path"),
        ("search s2s.com --tld aa", "leave out the extension"),
        ("raw DELETE customers/", "not an API path"),
    ],
)
def test_mistakes_are_refused(
    api: FakeApi, capsys: pytest.CaptureFixture[str], command: str, message: str
) -> None:
    api.lists["/domains"] = [{"id": 7, "domain": {"name": "example", "extension": "com"}}]
    with pytest.raises(SystemExit):
        cli.main(["-y", *command.split()])
    assert message in capsys.readouterr().err
    assert api.writes == []


def test_text_field_keeps_a_number_as_text(api: FakeApi) -> None:
    api.lists["/domains"] = [{"id": 7, "domain": {"name": "example", "extension": "com"}}]
    cli.main(["-y", "set", "example.com", "comments=2026"])
    assert api.writes == [("PUT", "/domains/7", {"comments": "2026"})]


def test_options_cannot_be_abbreviated() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["delete", "example.com", "--s"])


def test_records_that_are_already_right(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["-y", "dns-set", "example.com", "TXT", "@", "hello", "--ttl", "900"])
    assert "nothing to change" in capsys.readouterr().err
    assert api.writes == []


@pytest.mark.parametrize("command", ["retry example.com", "set example.com comments=x"])
def test_cost_that_cannot_be_known(
    api: FakeApi, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    api.lists["/domains"] = [{"id": 7, "domain": {"name": "example", "extension": "com"}}]
    cli.main(["-n", *command.split()])
    assert "cost: unknown" in capsys.readouterr().err


THREE_TLDS = [tld("aa", 5, 8), tld("bb", 6, 9), tld("cc", 7, 10)]
REGISTER = ["search", "s2s", "--register", "--owner", "XX1"]


@pytest.mark.parametrize(
    ("extensions", "typed", "registered"),
    [
        ("aa bb cc", "S2S.cc s2s.aa s2s.cc\ny\ny\n", ["cc", "aa"]),
        ("aa bb cc", "s2s.cc s2s.aa\ny\nn\n", ["cc"]),
        ("aa bb cc", "\n", []),
        ("aa bb cc", "", []),
        ("aa", "y\ny\n", ["aa"]),
        ("aa", "y\nn\n", []),
        ("aa", "\n", []),
    ],
)
def test_register_what_search_finds(
    api: FakeApi,
    monkeypatch: pytest.MonkeyPatch,
    extensions: str,
    typed: str,
    registered: list[str],
) -> None:
    api.tlds = list(THREE_TLDS)
    type_in(monkeypatch, typed)
    cli.main([*REGISTER, "--tld", *extensions.split()])
    bodies = [body for _, path, body in api.writes if path == "/domains"]
    assert [b["domain"]["extension"] for b in bodies if isinstance(b, dict)] == registered


def test_search_registers_nothing_it_should_not(
    api: FakeApi, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    api.tlds = list(THREE_TLDS)
    for typed, options, message in [
        ("s2s.aa other.aa\ny\n", REGISTER, "not in the list"),
        ("s2s.aa\n", ["-y", *REGISTER, "--premium"], "must be accepted explicitly"),
        ("", REGISTER[:3], "--register needs --owner"),
        ("", ["search", "s2s", "--owner", "XX1"], "add --register"),
        ("", ["--json", *REGISTER], "no --json"),
    ]:
        api.premium = {"s2s.aa"} if "--premium" in options else set()
        type_in(monkeypatch, typed)
        with pytest.raises(SystemExit):
            cli.main(options)
        assert message in capsys.readouterr().err
    type_in(monkeypatch, "s2s.aa\n")
    cli.main(["-n", *REGISTER])
    assert "dry run, nothing sent" in capsys.readouterr().err
    assert api.writes == []


def type_in(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    """Someone at a terminal who types this."""

    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Terminal(text))


def test_end_of_input_means_no(
    api: FakeApi, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    type_in(monkeypatch, "")
    cli.main(["nsgroup-rm", "mine"])
    captured = capsys.readouterr()
    assert "Apply?" in captured.err
    assert captured.out == ""
    assert api.writes == []


def test_unknown_extension(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.tlds = [tld("aa", 5, 5)]
    with pytest.raises(SystemExit):
        cli.main(["search", "s2s", "--tld", "aa", "nosuch"])
    assert "does not sell: nosuch" in capsys.readouterr().err


def test_one_thing_as_lines(capsys: pytest.CaptureFixture[str]) -> None:
    show_object(
        {
            "name": "aa",
            "empty": "",
            "none": None,
            "never": "0000-00-00 00:00:00",
            "price": {"amount": 0, "sold": True},
            "servers": [{"name": "ns1"}, {"name": "ns2"}],
            "words": ["one", "two"],
            "text": "first\nsecond",
        },
        as_json=False,
    )
    assert capsys.readouterr().out.splitlines() == [
        "name: aa",
        "price.amount: 0",
        "price.sold: true",
        "servers.1.name: ns1",
        "servers.2.name: ns2",
        "words: one",
        "words: two",
        "text: first second",
    ]


def test_yes_does_not_renew_a_premium_name(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.tlds = [tld("aa", 5, 8)]
    api.lists["/domains"] = [{"id": 7, "domain": {"name": "s2s", "extension": "aa"}}]
    api.premium = {"s2s.aa"}
    with pytest.raises(SystemExit):
        cli.main(["-y", "renew", "s2s.aa"])
    assert "premium: 8.00 EUR must be accepted explicitly" in capsys.readouterr().err
    assert api.writes == []
    cli.main(["-y", "renew", "s2s.aa", "--accept-premium", "8"])
    assert len(api.writes) == 1


@pytest.mark.parametrize("patterns", [["a", "b"], ["??"]])
def test_too_many_checks_names_the_option(
    api: FakeApi, capsys: pytest.CaptureFixture[str], patterns: list[str]
) -> None:
    api.tlds = [tld("aa", 1, 1)]
    with pytest.raises(SystemExit):
        cli.main(["search", *patterns, "--max-checks", "1"])
    assert "or allow more with --max-checks" in capsys.readouterr().err


SIGNED = {
    "id": 7,
    "domain": {"name": "example", "extension": "com"},
    "is_dnssec_enabled": True,
    "ns_group": "mine",
    "name_servers": [{"name": "ns1.openprovider.nl"}, {"name": "ns2.openprovider.be"}],
}


def test_change_of_nameservers_shows_what_goes_and_comes(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.lists["/domains"] = [{**SIGNED, "is_dnssec_enabled": False}]
    cli.main(["-n", "ns", "example.com", "ns2.openprovider.be", "ns1.other.net"])
    shown = capsys.readouterr().err
    assert shown.splitlines()[:2] == ["        - ns1.openprovider.nl", "        + ns1.other.net"]
    assert "zone in this account" not in shown
    cli.main(["-n", "ns", "example.com", "ns1.other.net", "ns2.other.net"])
    assert "zone in this account stays, but is not used there" in capsys.readouterr().err
    cli.main(["-n", "set", "example.com", "ns_group=other"])
    lines = capsys.readouterr().err.splitlines()
    assert lines[:2] == ["        - group mine", "        + group other"]
    assert api.writes == []


@pytest.mark.parametrize(
    "arguments",
    [
        ["ns", "example.com", "ns1.other.net", "ns2.other.net"],
        ["set", "example.com", "ns_group=other"],
        ["nsgroup-set", "mine", "ns1.other.net", "ns2.other.net"],
    ],
)
def test_dnssec_must_be_accepted(
    api: FakeApi, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    api.lists["/domains"] = [SIGNED]
    api.lists["/dns/nameservers/groups"] = [
        {"ns_group": "mine", "name_servers": SIGNED["name_servers"]}
    ]
    with pytest.raises(SystemExit):
        cli.main(["-y", *arguments])
    error = capsys.readouterr().err
    assert "DNSSEC" in error
    assert arguments[0] == "nsgroup-set" or "accept that with --accept-dnssec" in error
    assert "example.com" in error
    assert api.writes == []
    cli.main(["-y", *arguments, "--accept-dnssec"])
    assert len(api.writes) == 1


def test_help_warns_about_costs(capsys: pytest.CaptureFixture[str]) -> None:
    for command, warning in WARNINGS.items():
        with pytest.raises(SystemExit):
            cli.main([command, "--help"])
        assert warning in capsys.readouterr().out


UNSAFE = "a\x1b]0;title\x07\x9b2J\u202eb"


def test_the_api_cannot_steer_the_terminal(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.records = [{"type": "TXT", "name": "example.com", "value": f"{UNSAFE}\nfake", "ttl": 900}]
    cli.main(["dns", "example.com"])
    [line] = capsys.readouterr().out.splitlines()
    assert line.isprintable()
    assert r"a\u001b]0;title\u0007\u009b2J\u202eb\u000afake" in line


def test_json_stays_the_same_value(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.records = [{"type": "TXT", "name": "example.com", "value": UNSAFE, "ttl": 900}]
    cli.main(["--json", "dns", "example.com"])
    shown = capsys.readouterr().out
    assert printable(shown) == shown
    assert json.loads(shown)[0]["value"] == UNSAFE


def test_errors_and_warnings_are_safe_to_show(
    api: FakeApi, capsys: pytest.CaptureFixture[str]
) -> None:
    api.broken_answer = (500, json.dumps({"code": 1, "desc": UNSAFE}).encode())
    with pytest.raises(SystemExit):
        cli.main(["zones"])
    assert "\x1b" not in capsys.readouterr().err
    record = logging.LogRecord("x", logging.WARNING, "", 0, "%s", (UNSAFE,), None)
    assert "\x1b" not in cli._Formatter().format(record)


@pytest.mark.parametrize("text", ["café 日本 👩\u200d💻", "two\nlines", "a\tb"])
def test_ordinary_text_is_shown_as_it_is(text: str) -> None:
    assert printable(text) == text


def test_readable_name_is_shown_last(api: FakeApi, capsys: pytest.CaptureFixture[str]) -> None:
    api.lists["/dns/zones"] = [{"name": "xn--caf-dma.nl", "type": "master"}, {"name": "a.nl"}]
    cli.main(["zones"])
    first, second = capsys.readouterr().out.splitlines()
    assert first.startswith("xn--caf-dma.nl ")
    assert first.endswith("  (café.nl)")
    assert "(" not in second
    api.tlds = [tld("nl", 5, 6)]
    cli.main(["check", "café.nl"])
    line = capsys.readouterr().out
    assert line.startswith("xn--caf-dma.nl ")
    assert line.endswith("(café.nl)\n")


@pytest.mark.parametrize("options", [[], ["--json"]])
def test_output_that_is_not_utf8(
    api: FakeApi, monkeypatch: pytest.MonkeyPatch, options: list[str]
) -> None:
    api.lists["/dns/zones"] = [{"name": "xn--caf-dma.nl", "type": "é日𝄞"}]
    written = io.BytesIO()
    monkeypatch.setattr("sys.stdout", io.TextIOWrapper(written, encoding="ascii"))
    cli.main(["zones", *options])
    text = written.getvalue().decode("ascii")
    assert r"\u00e9\u65e5\ud834\udd1e" in text
    if options:
        assert json.loads(text)[0]["type"] == "é日𝄞"
