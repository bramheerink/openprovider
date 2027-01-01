"""The Tab key, as bash asks for it."""

import builtins
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from openprovider import Client, Config, cli
from openprovider.cli.completion import CONTACTS, DOMAINS, GROUPS, explained, remember, remembered

FIRST_TAB = "9"
SECOND_TAB = "63"

type PressTab = Callable[..., list[str]]


@pytest.fixture
def press_tab(tmp_path: Path) -> PressTab:
    client = Client(Config("me", "secret", cache_dir=tmp_path / ".cache/openprovider"))
    remember(client, DOMAINS, {"example.com": "expires 2027-05-01"})
    remember(client, CONTACTS, {"XX1": "Example BV", "XX2": "Ann Smith"})
    remember(client, GROUPS, {"mine": "ns1.example.net", "other": "ns2.example.net"})
    client.write_cache("tlds.json", [{"name": "com"}, {"name": "co.uk"}, {"name": "nl"}])

    def press(line: str, tab: str = FIRST_TAB) -> list[str]:
        answer = tmp_path / "answer"
        asked = {
            "COMP_LINE": line,
            "COMP_POINT": str(len(line)),
            "COMP_TYPE": tab,
            "_ARGCOMPLETE": "1",
            "_ARGCOMPLETE_SHELL": "bash",
            "_ARGCOMPLETE_STDOUT_FILENAME": str(answer),
            "HOME": str(tmp_path),
            "OPENPROVIDER_USERNAME": "me",
        }
        command = [sys.executable, "-m", "openprovider"]
        done = subprocess.run(command, env=os.environ | asked, check=True, capture_output=True)
        assert (done.stdout, done.stderr) == (b"", b"")
        return answer.read_text().split("\v")

    return press


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("openprovider regi", ["register "]),
        ("openprovider register example.li --max", ["--max-renew "]),
        ("openprovider autorenew example.com o", ["on", "off"]),
        ("openprovider dns example.com --type T", ["TLSA", "TXT"]),
        ("openprovider api ssl.list_o", ["ssl.list_orders "]),
        ("openprovider delete x", [""]),  # not the files in this directory
        ("openprovider delete ex", ["example.com "]),
        ("openprovider register ex", [""]),  # that one is yours already
        ("openprovider zone-create ex", ["example.com "]),
        ("openprovider register new.li --owner ", ["XX1", "XX2"]),
        ("openprovider nsgroup-rm ", ["mine", "other"]),
        ("openprovider tld co", ["co.uk", "com"]),
        ("openprovider set example.com is_l", ["is_locked="]),
        ("openprovider api domains.get_domain id=7 is_", ["is_deleted="]),
        ("openprovider raw P", ["POST", "PUT"]),
        ("openprovider delete example.com -y", ["-y "]),
    ],
)
def test_completes(press_tab: PressTab, line: str, found: list[str]) -> None:
    assert sorted(press_tab(line)) == sorted(found)


def test_second_tab_explains(press_tab: PressTab) -> None:
    lines = press_tab("openprovider nsgroup", SECOND_TAB)
    assert "nsgroup-rm   remove a nameserver group" in [line.rstrip() for line in lines]
    [line] = [x for x in press_tab("openprovider search x --max-", SECOND_TAB) if "renew" in x]
    assert "(default: no limit)" in line


def test_explains_what_it_cannot_complete(press_tab: PressTab) -> None:
    for tab in (FIRST_TAB, SECOND_TAB):
        lines = [line.split(maxsplit=1) for line in press_tab("openprovider register ", tab)]
        assert lines == [["<domain>", "full domain name, as in example.com"], []]
    # There can be nameservers here, but also options.
    names = [line.split()[0] for line in press_tab("openprovider ns example.com ") if line.strip()]
    assert names[0] == "<nameservers>"
    assert "--accept-dnssec" in names
    # Everything that is needed is there, so only options are left.
    assert "--owner" in press_tab("openprovider register new.li ")
    assert press_tab("openprovider contact ", SECOND_TAB)[0].split() == ["XX1", "Example", "BV"]


def test_nothing_is_known_before_login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OPENPROVIDER_USERNAME", raising=False)
    assert remembered(DOMAINS) == {}


def test_explanation_fits_the_terminal() -> None:
    lines = list(explained({"a": "x" * 500, "b": "short", "c": ""}))
    assert max(map(len, lines)) < 500
    assert lines[2] == "c"
    assert list(explained({"on": "same", "off": "same"})) == ["on", "off", "(same)"]


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_script(capsys: pytest.CaptureFixture[str], shell: str) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["--completion", shell])
    assert not e.value.code
    assert "openprovider" in capsys.readouterr().out


def test_without_argcomplete(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original = builtins.__import__

    def missing(name: str, *args: object) -> object:
        if name == "argcomplete":
            raise ImportError(name)
        return original(name, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(SystemExit):
        cli.main(["--completion", "bash"])
    assert "openprovider[completion]" in capsys.readouterr().err
    monkeypatch.setenv("_ARGCOMPLETE", "1")
    with pytest.raises(SystemExit) as e:
        cli.main(["delete", "example.com", "-y"])
    assert e.value.code == 1
