"""A local HTTP server that behaves like the parts of the API the tests use."""

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from openprovider import Client, Config


def price(amount: float) -> dict[str, object]:
    return {"reseller": {"price": amount, "currency": "EUR"}}


def tld(name: str, first: float, renew: float | None, min_years: int = 1) -> dict[str, object]:
    prices = {"create_price": price(first * 2), "reseller_price": price(first)}
    if renew is not None:
        prices["renew_price"] = price(renew)
    return {"name": name, "min_period": min_years, "prices": prices}


@dataclass
class FakeApi:
    url: str = ""
    valid_token: str = "token-1"
    logins: int = 0
    taken: set[str] = field(default_factory=set)
    premium: set[str] = field(default_factory=set)
    renewed_per_year: set[str] = field(default_factory=set)
    """Extensions whose listed renewal price is for one year, whatever min_period says."""
    tlds: list[dict[str, object]] = field(default_factory=list)
    records: list[dict[str, object]] = field(default_factory=list)
    writes: list[tuple[str, str, object]] = field(default_factory=list)
    lists: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    objects: dict[str, object] = field(default_factory=dict)
    owner_data: list[dict[str, object]] = field(default_factory=list)
    page_limit: int = 500
    hang_up: bool = False
    broken_answer: tuple[int, bytes] | None = None
    """HTTP status and body to answer everything with, except a login."""
    unanswered: set[str] = field(default_factory=set)
    slow: set[str] = field(default_factory=set)
    wake_up: threading.Event = field(default_factory=threading.Event)

    def handle(
        self, method: str, path: str, query: dict[str, list[str]], body: object, token: str
    ) -> tuple[int, dict[str, object]]:
        if path == "/auth/login":
            self.logins += 1
            assert isinstance(body, dict)
            if body["password"] != "secret":
                return 500, {"code": 196, "desc": "Authentication/Authorization Failed"}
            return 200, {"code": 0, "data": {"token": self.valid_token}}
        if token != f"Bearer {self.valid_token}":
            return 500, {"code": 196, "desc": "Authentication/Authorization Failed"}
        if path == "/domains/check":
            assert isinstance(body, dict)
            return self.check(body["domains"])
        if method != "GET":
            self.writes.append((method, path, body))
            if self.hang_up:
                raise ConnectionResetError
            return 200, {"code": 0, "data": {"success": True}}
        if path == "/tlds":
            only = query.get("extensions")
            return self.page([t for t in self.tlds if not only or t["name"] in only], query)
        if path == "/domains/prices":
            [found] = [t for t in self.tlds if t["name"] == query["domain.extension"][0]]
            key = "renew_price" if query["operation"] == ["renew"] else "reseller_price"
            assert isinstance(found["prices"], dict)
            amount = found["prices"][key]["reseller"]["price"] * int(query["period"][0])
            if key == "renew_price" and found["name"] not in self.renewed_per_year:
                assert isinstance(found["min_period"], int)
                amount /= found["min_period"]
            name = f"{query['domain.name'][0]}.{query['domain.extension'][0]}"
            is_premium = name in self.premium
            if query["domain.extension"][0] in self.unanswered:
                raise ConnectionResetError
            return 200, {
                "code": 0,
                "data": {"price": price(amount), "is_premium": is_premium},
            }
        if path == "/dns/zones/example.com/records":
            return self.page(self.records, query)
        if path in self.lists:
            return self.page(self.lists[path], query)
        if path == "/domains/additional-data/customers":
            return 200, {"code": 0, "data": self.owner_data}
        if path in self.objects:
            return 200, {"code": 0, "data": self.objects[path]}
        return 404, {"code": 1, "desc": "no such path"}

    def page(
        self, rows: list[dict[str, object]], query: dict[str, list[str]]
    ) -> tuple[int, dict[str, object]]:
        offset = int(query["offset"][0])
        results = rows[offset : offset + self.page_limit]
        return 200, {"code": 0, "data": {"results": results, "total": len(rows)}}

    def check(self, wanted: list[dict[str, str]]) -> tuple[int, dict[str, object]]:
        first = {t["name"]: t["prices"]["reseller_price"] for t in self.tlds}  # type: ignore[index]
        results = []
        for d in wanted:
            name = f"{d['name']}.{d['extension']}"
            if name in self.unanswered:
                raise ConnectionResetError
            if name in self.slow:
                self.wake_up.wait(10)
                raise ConnectionResetError
            result: dict[str, object] = {
                "domain": name,
                "status": "active" if name in self.taken else "free",
                "price": first[d["extension"]],
            }
            if name in self.premium:
                result |= {"is_premium": True, "price": price(25000)}
            results.append(result)
        return 200, {"code": 0, "data": {"results": results}}


@pytest.fixture
def api() -> Iterator[FakeApi]:
    fake = FakeApi()

    class Handler(BaseHTTPRequestHandler):
        def respond(self) -> None:
            url = urlsplit(self.path)
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                status, response = fake.handle(
                    self.command,
                    url.path,
                    parse_qs(url.query),
                    json.loads(raw) if raw else None,
                    self.headers.get("Authorization") or "",
                )
            except ConnectionResetError:
                self.close_connection = True
                return
            data = json.dumps(response).encode()
            if fake.broken_answer and url.path != "/auth/login":
                status, data = fake.broken_answer
            self.send_response(status)
            if status == HTTPStatus.FOUND:
                self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_DELETE = respond

        def log_message(self, format: str, *args: object) -> None:
            pass

    class Server(ThreadingHTTPServer):
        request_queue_size = 64  # the client opens many connections at once

    server = Server(("127.0.0.1", 0), Handler)
    fake.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield fake
    fake.wake_up.set()
    server.shutdown()
    thread.join()
    server.server_close()


@pytest.fixture
def client(api: FakeApi, tmp_path: Path) -> Client:
    return Client(Config("user", "secret", api_url=api.url, cache_dir=tmp_path))
