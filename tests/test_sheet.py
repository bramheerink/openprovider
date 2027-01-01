"""The public price sheet, which only narrows down a search."""

from decimal import Decimal

import pytest
from conftest import FakeApi, tld

from openprovider import search as search_module
from openprovider import sheet
from openprovider.client import Client
from openprovider.errors import TransportError, UnexpectedResponseError
from openprovider.search import Criteria, search
from openprovider.tlds import is_price_list_cached, list_tlds

HEADER = '"TLD","Years","Non members Price","Memberships Basic","Supreme"'


def test_lowest_yearly_price_of_any_membership(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sheet, "MIN_EXTENSIONS", 2)
    lines = [
        HEADER,
        '"aa","1","€10.59","€4.24","€4.24"',
        '"aa","2","€21.19","8.00","€8.48"',
        '"bb","1","€1,234.50","","€1,000.00"',
    ]
    assert sheet.parse_lowest_renewals(lines) == {"aa": Decimal(4), "bb": Decimal(1000)}


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ["<html>"],
        [HEADER, '"aa","1","€1.00","€1.00","€1.00"'],  # far too few
        [HEADER, '"aa","1","€1.00"'],
        [HEADER, '"aa"'],
        [HEADER, '"aa","1","free","",""'],
        [HEADER, '"aa","0","€1.00","",""'],
    ],
)
def test_another_sheet_than_expected(lines: list[str]) -> None:
    with pytest.raises(UnexpectedResponseError):
        sheet.parse_lowest_renewals(lines)


@pytest.fixture
def prices(api: FakeApi, monkeypatch: pytest.MonkeyPatch) -> dict[str, Decimal]:
    """What the sheet says; the search believes that the fake API is the real one."""
    api.tlds = [tld("aa", 5, 8), tld("bb", 5, 11), tld("cc", 5, 90), tld("long", 5, 8)]
    found = {"aa": Decimal(8), "bb": Decimal(9), "cc": Decimal(90), "long": Decimal(8)}
    monkeypatch.setattr(sheet, "fetch_lowest_renewals", lambda: found)
    monkeypatch.setattr(search_module, "DEFAULT_API_URL", api.url)
    return found


def test_only_the_prices_of_candidates_are_fetched(
    client: Client, prices: dict[str, Decimal]
) -> None:
    offers = search(client, ["s2s"], Criteria(max_tld_length=2, max_renew=Decimal(10)))
    # .bb got more expensive since the sheet was made: the price of the API decides.
    assert [str(o.name) for o in offers] == ["s2s.aa"]
    assert not is_price_list_cached(client)
    assert search(client, ["s2s"], Criteria(max_renew=Decimal(1))) == []


def test_price_that_went_down_since_the_sheet(client: Client, prices: dict[str, Decimal]) -> None:
    prices["aa"] = Decimal(11)
    offers = search(client, ["s2s"], Criteria(max_tld_length=2, max_renew=Decimal(10)))
    assert [str(o.name) for o in offers] == ["s2s.aa"]


def test_without_the_sheet_all_prices_are_fetched(
    client: Client, prices: dict[str, Decimal], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail() -> dict[str, Decimal]:
        raise TransportError("gone")

    monkeypatch.setattr(sheet, "fetch_lowest_renewals", fail)
    offers = search(client, ["s2s"], Criteria(max_tld_length=2))
    assert [o.name.extension for o in offers] == ["aa", "bb", "cc"]
    assert is_price_list_cached(client)


def test_sheet_is_not_needed_with_a_cached_list(client: Client, prices: dict[str, Decimal]) -> None:
    list_tlds(client)
    prices.clear()
    assert len(search(client, ["s2s"], Criteria(max_tld_length=2))) == 3
    assert search(client, ["s2s"], Criteria(max_tld_length=2), refresh=True) == []


def test_many_named_extensions(api: FakeApi, client: Client) -> None:
    names = [f"x{i}" for i in range(120)]
    api.tlds = [tld(name, 5, 8) for name in names]
    assert [t.name for t in list_tlds(client, names)] == names
