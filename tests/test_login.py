"""Where the credentials come from."""

import io
import stat
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FakeApi

from openprovider import (
    Client,
    Config,
    ConfigError,
    InvalidInputError,
    MissingCredentialsError,
    cli,
    load_config,
)
from openprovider.config import KEYS, save_credentials


@pytest.fixture(autouse=True)
def home(api: FakeApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OPENPROVIDER_API", api.url)
    api.objects["/resellers"] = {"balance": 5}
    return tmp_path


@pytest.fixture
def credentials(home: Path) -> Path:
    return home / ".config/openprovider/credentials"


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Callable[[str, str], list[str]]:
    """Someone who types lines and a password; returns the password questions."""

    def start(lines: str, password: str) -> list[str]:
        class Terminal(io.StringIO):
            def isatty(self) -> bool:
                return True

        questions: list[str] = []

        def getpass(question: str) -> str:
            questions.append(question)
            return password

        monkeypatch.setattr("sys.stdin", Terminal(lines))
        monkeypatch.setattr("getpass.getpass", getpass)
        return questions

    return start


type Start = Callable[[str, str], list[str]]


def test_password_is_asked_once_for_each_login(api: FakeApi, terminal: Start) -> None:
    save_credentials("user", None)
    questions = terminal("", "secret")
    cli.main(["reseller"])
    cli.main(["reseller"])
    assert questions == ["Openprovider password for user: "]
    assert api.logins == 1


def test_username_is_asked_too(api: FakeApi, terminal: Start, credentials: Path) -> None:
    terminal("user\n", "secret")
    cli.main(["reseller"])
    assert api.logins == 1
    assert not credentials.exists()


def test_nobody_to_ask(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO())
    with pytest.raises(SystemExit):
        cli.main(["reseller"])
    error = capsys.readouterr().err
    assert "no username" in error
    assert "openprovider login --new" in error


@pytest.mark.parametrize(("answer", "is_stored"), [("y", True), ("", False)])
def test_new_login(terminal: Start, credentials: Path, answer: str, is_stored: bool) -> None:
    credentials.parent.mkdir(parents=True)
    credentials.write_text(
        "# mine\nOPENPROVIDER_USERNAME=old\nOPENPROVIDER_PASSWORD=old\nOPENPROVIDER_IP=192.0.2.1\n"
    )
    credentials.chmod(0o600)
    terminal(f"user\n{answer}\n", "secret")
    cli.main(["login", "--new"])
    text = credentials.read_text()
    assert text.startswith('OPENPROVIDER_USERNAME="user"\n')
    assert text.endswith("# mine\nOPENPROVIDER_IP=192.0.2.1\n")
    assert ("secret" in text, "old" in text) == (is_stored, False)
    assert stat.S_IMODE(credentials.stat().st_mode) == 0o600


def test_first_login_asks_everything_once(terminal: Start, credentials: Path) -> None:
    questions = terminal("user\ny\n", "secret")
    cli.main(["login", "--new"])
    assert questions == ["Openprovider password for user: "]
    assert load_config(credentials).password == "secret"


def test_new_login_repairs_the_file(terminal: Start, credentials: Path) -> None:
    credentials.parent.mkdir(parents=True)
    credentials.write_text("OPENPROVIDER_PASSWORD=a\nOPENPROVIDER_PASSWORD_COMMAND=b\n")
    terminal("user\ny\n", "secret")
    cli.main(["login", "--new"])
    assert load_config(credentials).password == "secret"


@pytest.mark.parametrize("lines", ["", "\n"])
def test_no_username_typed(api: FakeApi, terminal: Start, credentials: Path, lines: str) -> None:
    terminal(lines, "secret")
    with pytest.raises(SystemExit) as e:
        cli.main(["login", "--new"])
    assert (e.value.code, api.logins, credentials.exists()) == (1, 0, False)


def test_end_of_input_at_the_password(
    terminal: Start, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def getpass(question: str) -> str:
        raise EOFError

    terminal("user\n", "")
    monkeypatch.setattr("getpass.getpass", getpass)
    with pytest.raises(SystemExit):
        cli.main(["reseller"])
    assert "error: no answer" in capsys.readouterr().err


def test_earlier_login_is_enough_without_a_terminal(
    api: FakeApi,
    terminal: Start,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    save_credentials("user", None)
    monkeypatch.setattr("sys.stdin", io.StringIO())
    with pytest.raises(SystemExit):
        cli.main(["reseller"])
    assert "no password for user" in capsys.readouterr().err
    terminal("", "secret")
    cli.main(["login"])
    monkeypatch.setattr("sys.stdin", io.StringIO())
    cli.main(["reseller"])
    assert api.logins == 1


@pytest.mark.parametrize(("options", "password"), [([], "wrong"), (["-n"], "secret")])
def test_nothing_is_stored(
    terminal: Start, credentials: Path, options: list[str], password: str
) -> None:
    questions = terminal("user\ny\n", password)
    try:
        cli.main(["login", "--new", *options])
    except SystemExit:
        assert password == "wrong"
    assert len(questions) == 1
    assert not credentials.exists()


def test_stored_password_with_odd_characters(home: Path) -> None:
    path = home / "credentials"
    for password in ('a"b', "'quoted'", " # = $x ", '"'):
        save_credentials("user", password, path)
        assert load_config(path).password == password


@pytest.mark.parametrize("bad", ["a\nOPENPROVIDER_API=https://example.net", "a\u2028b", ""])
def test_values_that_would_damage_the_file(home: Path, bad: str) -> None:
    path = home / "credentials"
    with pytest.raises(InvalidInputError):
        save_credentials("user", bad, path)
    with pytest.raises(InvalidInputError):
        save_credentials(bad, None, path)
    assert not path.exists()


def test_link_to_the_credentials_stays(home: Path) -> None:
    link, target = home / "link", home / "dotfiles"
    link.symlink_to(target)
    save_credentials("user", "secret", link)
    assert link.is_symlink()
    assert load_config(target).username == "user"


def test_file_that_is_not_text(home: Path) -> None:
    path = home / "credentials"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(path)
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(home)


def test_broken_address() -> None:
    with pytest.raises(ConfigError, match="not a web address"):
        Config("user", "secret", api_url="https://[::1")


def test_password_command_with_more_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "user")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD_COMMAND", r"printf 'secret\nurl: example.com\n'")
    Client(load_config()).login()


def test_failing_password_command_keeps_its_arguments_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "user")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD_COMMAND", "false --token hunter2")
    with pytest.raises(ConfigError) as e:
        Client(load_config()).login()
    assert "hunter2" not in str(e.value)


def test_password_command(api: FakeApi, monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    calls = home / "calls"
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "user")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD_COMMAND", f"sh -c 'echo x >> {calls}; echo secret'")
    client = Client(load_config())
    assert not calls.exists()
    client.get("resellers")
    Client(load_config()).get("resellers")
    assert calls.read_text() == "x\n"


@pytest.mark.parametrize("command", ["false", "true", "no-such-command-here", "echo 'open"])
def test_password_command_that_fails(monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "user")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD_COMMAND", command)
    with pytest.raises(ConfigError, match="OPENPROVIDER_PASSWORD_COMMAND"):
        Client(load_config()).login()


def test_environment_replaces_the_password_of_the_file(
    monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    path = home / "credentials"
    path.write_text("OPENPROVIDER_USERNAME=user\nOPENPROVIDER_PASSWORD_COMMAND=false\n")
    monkeypatch.setenv("OPENPROVIDER_PASSWORD", "secret")
    assert load_config(path).password == "secret"
    monkeypatch.setenv("OPENPROVIDER_PASSWORD_COMMAND", "true")
    with pytest.raises(ConfigError, match="not both"):
        load_config(path)


def test_password_that_others_can_read(home: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = home / "credentials"
    save_credentials("user", "secret", path)
    load_config(path)
    assert caplog.text == ""
    path.chmod(0o644)
    load_config(path)
    assert "chmod 600" in caplog.text


def test_missing_password(home: Path) -> None:
    path = home / "credentials"
    save_credentials("user", None, path)
    with pytest.raises(MissingCredentialsError):
        load_config(path)


def test_function_as_password(api: FakeApi) -> None:
    Client(Config("user", lambda: "secret", api_url=api.url)).login()
    assert api.logins == 1
