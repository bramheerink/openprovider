"""HTTP client: login, token cache, error handling and paging."""

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPException, HTTPResponse
from typing import Final

from . import _validate
from ._files import write_private
from ._json import JsonObject, as_object, get_int, get_object, get_objects, get_str
from .config import Config, load_config
from .errors import (
    ApiError,
    AuthenticationError,
    InvalidInputError,
    NoAnswerError,
    TransportError,
    UnexpectedResponseError,
)

TOKEN_MAX_AGE_SECONDS: Final = 47 * 3600  # tokens live 48 hours
TIMEOUT_SECONDS: Final = 60
# Trying a wrong password again and again could lock the account.
REFUSED_LOGIN_SECONDS: Final = 60
PAGE_SIZE: Final = 500
MAX_PARALLEL_REQUESTS: Final = 8
TOKEN_CACHE: Final = "token.json"
# From a server in between: whether the API got the request, nobody knows.
GATEWAY_ERRORS: Final = (
    HTTPStatus.BAD_GATEWAY,
    HTTPStatus.SERVICE_UNAVAILABLE,
    HTTPStatus.GATEWAY_TIMEOUT,
)
# Sent with HTTP 500, not 401, for a wrong password and a missing or expired token.
CODE_NOT_AUTHENTICATED: Final = 196

log = logging.getLogger("openprovider")


@dataclass(frozen=True)
class _RefusedLogin:
    config: Config
    time: float
    status: int
    code: int
    message: str


@dataclass(frozen=True)
class Change:
    """A request that modifies something. Inspect it, then pass it to Client.apply().

    Making one sends nothing. Applying it never sends it again after a timeout or server error.
    """

    method: str
    path: str
    body: Mapping[str, object] | None = None
    params: Mapping[str, object] | None = None
    check: Callable[["Client"], None] | None = field(default=None, compare=False, repr=False)
    """Called by Client.apply() before it sends anything; it raises an error to stop."""

    def __post_init__(self) -> None:
        _validate.api_path(self.path)
        try:
            json.dumps(self.body, allow_nan=False)
        except (TypeError, ValueError) as e:
            raise InvalidInputError(f"cannot be sent as JSON: {e}") from e


class _AnyStatus(urllib.request.HTTPErrorProcessor):
    """Return every answer as it is. A redirect is not followed: that would turn a change
    into a GET, which then looks like a success."""

    def http_response(
        self, request: urllib.request.Request, response: HTTPResponse
    ) -> HTTPResponse:
        return response

    https_response = http_response


class Client:
    """Connection to the Openprovider API. Safe to share between threads."""

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or load_config()
        self._token: str | None = None
        self._lock = threading.Lock()
        self._is_token_accepted = False
        self._refused: _RefusedLogin | None = None
        self._opener = urllib.request.build_opener(_AnyStatus)

    def get(self, path: str, params: Mapping[str, object] | None = None) -> JsonObject:
        return self.request("GET", path, params)

    def apply(self, change: Change) -> JsonObject:
        """Send a change to the API, if its own check allows that."""
        if change.check:
            change.check(self)
        try:
            return self.request(change.method, change.path, change.params, change.body)
        except (NoAnswerError, UnexpectedResponseError) as e:
            raise NoAnswerError(
                f"{e}; the change may have been made, so check that before you try again"
            ) from e

    def request(
        self,
        method: str,
        path: str,
        params: Mapping[str, object] | None = None,
        body: Mapping[str, object] | None = None,
        *,
        timeout: float = TIMEOUT_SECONDS,
    ) -> JsonObject:
        """Call the API and return "data" from the response, which must be an object."""
        data = self.call(method, path, params, body, timeout=timeout)
        return {} if data is None else as_object(data)

    def call(
        self,
        method: str,
        path: str,
        params: Mapping[str, object] | None = None,
        body: Mapping[str, object] | None = None,
        *,
        timeout: float = TIMEOUT_SECONDS,
    ) -> object:
        """Call the API and return "data" from the response as is; logs in when needed.

        timeout is how many seconds the API may be silent. Logging in does not count.
        """
        _validate.api_path(path)
        _validate.timeout(timeout)
        token = self._get_token()
        status, response = self._send(method, path, params, body, token, timeout)
        if status == HTTPStatus.UNAUTHORIZED or response.get("code") == CODE_NOT_AUTHENTICATED:
            token = self._get_token(rejected=token)
            status, response = self._send(method, path, params, body, token, timeout)
        self._is_token_accepted = True
        code = get_int(response, "code", 0)
        if status == HTTPStatus.TOO_MANY_REQUESTS:  # refused, whatever else the answer has
            raise ApiError(status, code, get_str(response, "desc") or "too many requests")
        is_error = status >= HTTPStatus.MULTIPLE_CHOICES
        if method != "GET" and ("code" not in response or (is_error and code == 0)):
            raise UnexpectedResponseError(f"HTTP {status} without a clear result")
        if is_error or code != 0:
            raise ApiError(status, code, get_str(response, "desc") or str(response))
        for w in get_objects(response, "warnings"):
            log.warning("%s: %s %s", w.get("code"), w.get("desc"), w.get("data") or "")
        return response.get("data")

    def list_all(self, path: str, params: Mapping[str, object] | None = None) -> list[JsonObject]:
        """All results of a paged endpoint. Pages after the first load in parallel.

        Logs a warning when the API gives fewer than the total it reports. That is no error:
        for some lists its total is always too high.
        """

        def page(offset: int) -> JsonObject:
            return self.get(path, {**(params or {}), "limit": PAGE_SIZE, "offset": offset})

        first = page(0)
        results = get_objects(first, "results")
        total = get_int(first, "total", len(results))
        if results and len(results) < total:
            offsets = range(len(results), total, len(results))
            with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
                for data in pool.map(page, offsets):
                    results += get_objects(data, "results")
        if len(results) < total:
            log.warning(
                "%s: got %d of the %d results that the API reports", path, len(results), total
            )
        return results

    def login(self) -> None:
        """Log in again, even when a valid token is cached.

        Also right after a refused login. Other calls do not try that again for a minute,
        unless config is replaced.
        """
        with self._lock:
            self._token = self._login()
            self._refused = None

    def ensure_login(self, timeout: float = TIMEOUT_SECONDS) -> None:
        """Log in unless there is a token that works. Do this before starting threads: a
        question for the password then comes from the main thread.
        """
        self._get_token()
        if not self._is_token_accepted:  # it comes from the cache and may have expired
            try:
                self.request("GET", "resellers", timeout=timeout)
            except AuthenticationError:
                raise
            except (ApiError, NoAnswerError, UnexpectedResponseError):
                pass  # not about the login; what comes next may still work

    def _get_token(self, rejected: str | None = None) -> str:
        with self._lock:
            if self._token is None:
                self._token = self._cached_token()
            if self._token is None or self._token == rejected:
                self._raise_if_just_refused()
                try:
                    self._token = self._login()
                except AuthenticationError as e:
                    if e.code == CODE_NOT_AUTHENTICATED or e.status == HTTPStatus.UNAUTHORIZED:
                        self._refused = _RefusedLogin(
                            self.config, time.monotonic(), e.status, e.code, e.message
                        )
                    raise
            return self._token

    def _raise_if_just_refused(self) -> None:
        r = self._refused
        if (
            r is not None
            and r.config is self.config
            and time.monotonic() - r.time < REFUSED_LOGIN_SECONDS
        ):
            raise AuthenticationError(r.status, r.code, r.message)

    def _login(self) -> str:
        try:
            token = self._request_token()
        except (NoAnswerError, UnexpectedResponseError) as e:
            # Not a NoAnswerError: that would say that the change after it may have been made.
            raise TransportError(f"cannot log in: {e}") from e
        self.write_cache(TOKEN_CACHE, token)
        self._is_token_accepted = True
        return token

    def _request_token(self) -> str:
        password = self.config.password
        credentials = {
            "username": self.config.username,
            "password": password if isinstance(password, str) else password(),
            "ip": self.config.ip,
        }
        status, response = self._send("POST", "auth/login", body=credentials)
        code = get_int(response, "code", 0)
        if status != HTTPStatus.OK or code != 0:
            raise AuthenticationError(status, code, get_str(response, "desc") or "login failed")
        token = get_str(get_object(response, "data"), "token")
        if not token:
            raise UnexpectedResponseError("the answer has no token")
        return token

    def _cached_token(self) -> str | None:
        token = self.read_cache(TOKEN_CACHE, TOKEN_MAX_AGE_SECONDS)
        return token if isinstance(token, str) else None

    def read_cache(self, name: str, max_age_seconds: float) -> object:
        """A value saved by write_cache() for this account, or None when absent or too old."""
        if self.config.cache_dir is None:
            return None
        path = self.config.cache_dir / name
        try:
            cached = as_object(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, UnexpectedResponseError):
            return None  # absent, unreadable or damaged: fetch again
        saved = cached.get("ts")
        if (
            not isinstance(saved, (int, float))
            or time.time() - saved >= max_age_seconds
            or cached.get("user") != self.config.username
            or cached.get("api") != self.config.api_url
        ):
            return None
        return cached.get("value")

    def write_cache(self, name: str, value: object) -> None:
        directory = self.config.cache_dir
        if directory is None:
            return
        cached = {
            "ts": time.time(),
            "user": self.config.username,
            "api": self.config.api_url,
            "value": value,
        }
        try:
            write_private(directory / name, json.dumps(cached))
        except OSError as e:
            log.warning("cannot write the cache in %s: %s", directory, e)

    def _send(
        self,
        method: str,
        path: str,
        params: Mapping[str, object] | None = None,
        body: Mapping[str, object] | None = None,
        token: str | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> tuple[int, JsonObject]:
        url = f"{self.config.api_url.rstrip('/')}/{path.lstrip('/')}"
        if params:
            url += "?" + _encode(params)
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        request.add_header("Accept", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with self._opener.open(request, timeout=timeout) as r:
                status, raw = r.status, r.read()
        except urllib.error.URLError as e:  # before or while sending
            raise TransportError(f"cannot reach {self.config.api_url}: {e.reason}") from e
        except (OSError, HTTPException) as e:  # while waiting for the answer
            raise NoAnswerError(f"no answer from {self.config.api_url}: {e!r}") from e
        if status in GATEWAY_ERRORS:
            raise NoAnswerError(f"no answer from {self.config.api_url}: HTTP {status}")
        try:
            return status, as_object(json.loads(raw)) if raw else {}
        except ValueError as e:
            if status == HTTPStatus.TOO_MANY_REQUESTS:
                return status, {}
            raise UnexpectedResponseError(f"HTTP {status}: not JSON: {raw[:300]!r}") from e


def _encode(params: Mapping[str, object]) -> str:
    pairs: list[tuple[str, str]] = []
    for key, value in params.items():
        for v in value if isinstance(value, (list, tuple)) else [value]:
            pairs.append((key, str(v).lower() if isinstance(v, bool) else str(v)))
    return urllib.parse.urlencode(pairs)
