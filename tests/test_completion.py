"""The Tab key, as bash asks for it."""

import builtins
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from openprovider import cli
from openprovider.cli.completion import explained

FIRST_TAB = "9"
SECOND_TAB = "63"

type PressTab = Callable[..., list[str]]


@pytest.fixture
def press_tab(tmp_path: Path) -> PressTab:
    def press(line: str, tab: str = FIRST_TAB) -> list[str]:
        answer = tmp_path / "answer"
        asked = {
            "COMP_LINE": line,
            "COMP_POINT": str(len(line)),
            "COMP_TYPE": tab,
            "_ARGCOMPLETE": "1",
            "_ARGCOMPLETE_SHELL": "bash",
            "_ARGCOMPLETE_STDOUT_FILENAME": str(answer),
            # There is nothing here, so this fails if completing would contact the API.
            "HOME": str(tmp_path),
            "OPENPROVIDER_API": "http://127.0.0.1:9",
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
        ("openprovider delete ", [""]),  # not the files in this directory
        ("openprovider delete example.com -y", ["-y "]),
    ],
)
def test_completes(press_tab: PressTab, line: str, found: list[str]) -> None:
    assert sorted(press_tab(line)) == sorted(found)


def test_second_tab_explains(press_tab: PressTab) -> None:
    lines = press_tab("openprovider nsgroup", SECOND_TAB)
    assert "nsgroup-rm   remove a nameserver group" in [line.rstrip() for line in lines]
    [line] = [x for x in press_tab("openprovider search x --max-", SECOND_TAB) if "renew" in x]
    assert "(default: 15)" in line


def test_explanation_fits_the_terminal() -> None:
    lines = list(explained({"a": "x" * 500, "b": "short", "c": ""}))
    assert max(map(len, lines)) < 500
    assert lines[2] == "c"
    assert list(explained({"on": "same", "off": "same"})) == ["on", "off"]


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
