from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeApi, tld

from openprovider import (
    ApiError,
    AuthenticationError,
    Change,
    Client,
    Config,
    ConfigError,
    InvalidInputError,
    NoAnswerError,
    TransportError,
    domains,
    load_config,
)
from openprovider.domains import Settings, check_domain, parse_domain


def test_token_is_cached_privately_and_reused(api: FakeApi, client: Client) -> None:
    client.list_all("tlds")
    Client(client.config).list_all("tlds")
    assert api.logins == 1
    assert client.config.cache_dir is not None
    assert (client.config.cache_dir / "token.json").stat().st_mode & 0o777 == 0o600


def test_logs_in_again_when_token_expired(api: FakeApi, client: Client) -> None:
    client.list_all("tlds")
    api.valid_token = "token-2"
    client.list_all("tlds")
    assert api.logins == 2


def test_wrong_password(api: FakeApi) -> None:
    with pytest.raises(AuthenticationError):
        Client(Config("user", "wrong", api_url=api.url)).get("tlds")
    assert api.logins == 1


def test_api_error_has_code(client: Client) -> None:
    with pytest.raises(ApiError) as e:
        client.get("nope")
    assert (e.value.status, e.value.code) == (404, 1)


def test_unreachable() -> None:
    with pytest.raises(TransportError):
        Client(Config("user", "secret", api_url="http://127.0.0.1:1")).get("tlds")


def test_all_pages_in_order(api: FakeApi, client: Client) -> None:
    api.tlds = [tld(f"t{i}", 1, 1) for i in range(23)]
    api.page_limit = 5  # smaller than the page size we ask for
    assert [t["name"] for t in client.list_all("tlds")] == [f"t{i}" for i in range(23)]


@pytest.mark.parametrize(("given", "missing"), [(0, 3), (2, 1), (3, 0)])
def test_incomplete_list_is_told(
    api: FakeApi,
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    given: int,
    missing: int,
) -> None:
    api.tlds = [tld(f"t{i}", 1, 1) for i in range(given)]
    right = api.page

    def page(*args: Any) -> tuple[int, dict[str, object]]:
        status, answer = right(*args)
        assert isinstance(answer["data"], dict)
        answer["data"]["total"] += missing
        return status, answer

    monkeypatch.setattr(api, "page", page)
    assert len(client.list_all("tlds")) == given
    expected = [f"tlds: got {given} of the 3 results that the API reports"] if missing else []
    assert caplog.messages == expected


def test_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "OPENPROVIDER_USERNAME",
        "OPENPROVIDER_PASSWORD",
        "OPENPROVIDER_IP",
        "OPENPROVIDER_API",
    ):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "credentials"
    with pytest.raises(ConfigError):
        load_config(path)
    path.write_text("# comment=1\nOPENPROVIDER_USERNAME=me\nOPENPROVIDER_PASSWORD='p=w'\n")
    monkeypatch.setenv("OPENPROVIDER_USERNAME", "env")
    config = load_config(path)
    assert (config.username, config.password) == ("env", "p=w")
    assert "p=w" not in repr(config)


def test_change_without_an_answer(api: FakeApi, client: Client) -> None:
    api.hang_up = True
    with pytest.raises(NoAnswerError, match="may have been made"):
        client.apply(Change("POST", "domains/7/renew", {"period": 1}))
    assert len(api.writes) == 1


CHANGES = {
    "register": domains.create_domain("s2s.aa", Settings(owner="XX1")),
    "transfer": domains.transfer_domain("s2s.aa", Settings(owner="XX1"), "c0de"),
    "renew": Change("POST", "domains/7/renew", {"period": 1}),
    "trade": Change("POST", "domains/trade", {"owner_handle": "XX1"}),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_change_that_times_out_is_sent_once(
    api: FakeApi, client: Client, monkeypatch: pytest.MonkeyPatch, change: Change
) -> None:
    api.tlds = [tld("aa", 5, 5)]
    right = api.handle

    def slow(method: str, path: str, *args: Any) -> tuple[int, dict[str, object]]:
        answer = right(method, path, *args)
        if api.writes:
            api.wake_up.wait(10)
        return answer

    request = client.request
    monkeypatch.setattr(api, "handle", slow)
    monkeypatch.setattr(client, "request", lambda *args: request(*args, timeout=0.3))
    with pytest.raises(NoAnswerError, match="may have been made"):
        client.apply(change)
    assert len(api.writes) == 1


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ((200, b'{"code": 311, "desc": "not enough money"}'), "code 311: not enough money"),
        ((429, b'{"code": 7, "desc": "slow down"}'), "HTTP 429, code 7: slow down"),
        ((429, b'{"desc": ""}'), "too many requests"),
        ((429, b"<html>"), "too many requests"),
        ((429, b""), "too many requests"),
    ],
)
def test_refused_change_is_sent_once(
    api: FakeApi, client: Client, answer: tuple[int, bytes], message: str
) -> None:
    api.broken_answer = answer
    with pytest.raises(ApiError, match=message):
        client.apply(Change("POST", "domains/7/renew", {"period": 1}))
    assert len(api.writes) == 1


def test_unusable_cache_is_no_problem(api: FakeApi, tmp_path: Path) -> None:
    path = tmp_path / "a-file"
    path.touch()
    Client(Config("user", "secret", api_url=api.url, cache_dir=path)).login()
    assert api.logins == 1


@pytest.mark.parametrize(
    "answer",
    [
        (504, b"<html>"),
        (504, b'{"code": 1}'),
        (502, b""),
        (200, b"<html>"),
        (302, b"<p>"),
        (500, b""),
        (204, b""),
        (408, b"{}"),
        (500, b'{"code": 0}'),
        (302, b""),
    ],
)
def test_change_with_an_unusable_answer(
    api: FakeApi, client: Client, answer: tuple[int, bytes]
) -> None:
    api.broken_answer = answer
    with pytest.raises(NoAnswerError, match="may have been made"):
        client.apply(Change("POST", "domains/7/renew", {"period": 1}))
    assert len(api.writes) == 1


def test_no_answer_to_the_login_is_not_about_the_change(
    api: FakeApi, client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang_up(*args: object) -> tuple[int, dict[str, object]]:
        raise ConnectionResetError

    monkeypatch.setattr(api, "handle", hang_up)
    with pytest.raises(TransportError, match="cannot log in") as e:
        client.apply(Change("POST", "domains/7/renew", {"period": 1}))
    assert not isinstance(e.value, NoAnswerError)


def test_wrong_password_is_tried_once(api: FakeApi) -> None:
    client = Client(Config("user", "wrong", api_url=api.url))
    with pytest.raises(AuthenticationError):
        check_domain(client, [parse_domain(f"n{i}.aa") for i in range(30)])
    assert api.logins == 1


def test_expired_token_and_wrong_password(api: FakeApi, tmp_path: Path) -> None:
    Client(Config("user", "secret", api_url=api.url, cache_dir=tmp_path)).login()
    api.valid_token = "token-2"
    wrong = Config("user", "wrong", api_url=api.url, cache_dir=tmp_path)
    with pytest.raises(AuthenticationError):
        check_domain(Client(wrong), [parse_domain(f"n{i}.aa") for i in range(30)])
    assert api.logins == 2
    client = Client(wrong)
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(client.get, "resellers") for _ in range(30)]
    assert all(isinstance(f.exception(), AuthenticationError) for f in futures)
    assert api.logins == 3


def test_threads_share_a_refused_login(api: FakeApi) -> None:
    client = Client(Config("user", "wrong", api_url=api.url))
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(client.get, "resellers") for _ in range(30)]
    errors = {f.exception() for f in futures}
    assert len(errors) == 30  # each its own: a shared one would keep growing
    assert all(isinstance(e, AuthenticationError) for e in errors)
    assert api.logins == 1


def test_temporary_login_failure_is_forgotten(
    api: FakeApi, client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    right = api.handle

    def busy(*args: Any) -> tuple[int, dict[str, object]]:
        return 429, {"code": 1, "desc": "try later"}

    monkeypatch.setattr(api, "handle", busy)
    with pytest.raises(AuthenticationError, match="try later"):
        client.list_all("tlds")
    monkeypatch.setattr(api, "handle", right)
    assert client.list_all("tlds") == []


def test_new_config_after_a_refused_login(api: FakeApi, client: Client) -> None:
    right = client.config
    client.config = replace(right, password="wrong")
    with pytest.raises(AuthenticationError):
        client.list_all("tlds")
    client.config = right
    assert client.list_all("tlds") == []


def test_check_works_when_the_first_request_fails(
    api: FakeApi, client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.login()
    api.tlds = [tld("aa", 5, 5)]
    right = api.handle

    def handle(method: str, path: str, *rest: Any) -> tuple[int, dict[str, object]]:
        return (503, {}) if path == "/resellers" else right(method, path, *rest)

    monkeypatch.setattr(api, "handle", handle)
    [found] = check_domain(Client(client.config), [parse_domain("s2s.aa")])
    assert found.is_free


def test_login_after_a_refused_one(api: FakeApi, tmp_path: Path) -> None:
    passwords = iter(["secret", "wrong", "secret"])
    client = Client(Config("user", lambda: next(passwords), api_url=api.url, cache_dir=tmp_path))
    client.login()
    api.valid_token = "token-2"
    api.objects["/resellers"] = {"balance": 5}
    for _ in range(2):
        with pytest.raises(AuthenticationError):
            client.get("resellers")
    client.login()
    assert client.get("resellers") == {"balance": 5}


def test_change_that_cannot_be_json() -> None:
    with pytest.raises(InvalidInputError, match="JSON"):
        Change("POST", "domains", {"period": float("inf")})
