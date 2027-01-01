import time
from dataclasses import replace
from decimal import Decimal

import pytest
from conftest import FakeApi, tld

from openprovider import ApiError, Client, InvalidInputError, NoAnswerError, UnexpectedResponseError
from openprovider.domains import (
    CODE_CALLS_LIMIT,
    NAMES_PER_CHECK,
    Availability,
    Problem,
    check_domain,
    parse_domain,
)
from openprovider.search import Criteria, Progress, TooManyChecksError, expand, search
from openprovider.tlds import list_tlds


def names(client: Client, patterns: list[str], criteria: Criteria) -> list[str]:
    return [str(o.name) for o in search(client, patterns, criteria)]


def test_expand() -> None:
    assert expand("s2s") == ["s2s"]
    assert expand("a#") == [f"a{i}" for i in range(10)]
    assert len(expand("?")) == 26
    assert len(expand("*")) == 36
    with pytest.raises(TooManyChecksError):
        expand("********************")


def test_first_year_bait_is_dropped(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 0.99, 30), tld("bb", 9, 8), tld("cc", 7, 6), tld("dd", 5, None)]
    assert names(client, ["s2s"], Criteria(max_renew=Decimal(15))) == ["s2s.cc", "s2s.bb"]


def test_other_criteria(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 50, 5), tld("long", 1, 1), tld("cc", 5, 5)]
    api.taken = {"s2s.cc"}
    criteria = Criteria(max_tld_length=2, max_first_year=Decimal(10))
    assert names(client, ["s2s"], criteria) == ["s2s.aa"]
    assert names(client, ["s2s"], Criteria(tlds=("long",))) == ["s2s.long"]


def test_premium_names(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5)]
    api.premium = {"ab.aa"}
    assert names(client, ["ab"], Criteria()) == []
    [offer] = search(client, ["ab"], Criteria(include_premium=True))
    assert offer.renew is None


def test_what_is_left_out_is_reported(
    api: FakeApi, client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    two_years = tld("bb", 100, 10, min_years=2)
    api.tlds = [tld("aa", 5, 5), two_years, tld("cc", 5, 392.82), tld("dd", 5, None)]
    api.premium = {"ab.aa"}
    everything = Criteria(max_renew=Decimal(15), max_first_year=Decimal(10))
    named = replace(everything, tlds=("aa", "bb", "cc", "dd"))
    assert names(client, ["ab"], named) == []
    assert caplog.messages == [
        "skipped, renewal above 15 a year, 2: .cc (392.82 EUR) .dd (price unknown)",
        "free but premium, left out, 1: ab.aa",
        "free but first year above 10, left out, 1: ab.bb (50.00 EUR)",
    ]
    caplog.clear()
    # Without named extensions, leaving out the expensive ones is what the limit is for.
    assert names(client, ["cd"], everything) == ["cd.aa"]
    assert caplog.messages == []


def test_free_name_without_a_price_is_reported(
    api: FakeApi,
    client: Client,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api.tlds = [tld("aa", 5, 5)]
    answer = {"code": 0, "data": {"results": [{"domain": "ab.aa", "status": "free"}]}}
    monkeypatch.setattr(api, "check", lambda _: (200, answer))
    assert names(client, ["ab"], Criteria()) == []
    assert caplog.messages == ["free but without a price, left out, 1: ab.aa"]


def test_search_is_bounded(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5)]
    with pytest.raises(TooManyChecksError):
        search(client, ["s#s"], Criteria(), max_checks=19)


def test_check_domain_keeps_order(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5)]
    wanted = [parse_domain(f"n{i}.aa") for i in range(40)]
    assert [a.name for a in check_domain(client, wanted)] == wanted


def test_names_of_one_extension_share_requests(
    api: FakeApi, client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5)]
    api.unanswered = {"n3.aa"}
    asked: list[list[str]] = []
    right = api.check

    def check(wanted: list[dict[str, str]]) -> tuple[int, dict[str, object]]:
        asked.append([f"{d['name']}.{d['extension']}" for d in wanted])
        return right(wanted)

    monkeypatch.setattr(api, "check", check)
    found = check_domain(
        client, [parse_domain(f"n{i}.{t}") for i in range(NAMES_PER_CHECK) for t in ("aa", "bb")]
    )
    # The group with the bad name is asked again one by one; only that name stays unknown.
    assert sorted({len(names) for names in asked}) == [1, NAMES_PER_CHECK]
    assert all(len({name.partition(".")[2] for name in names}) == 1 for names in asked)
    assert [str(a.name) for a in found if a.is_unknown] == ["n3.aa"]


@pytest.mark.parametrize(
    "refusal",
    [
        (500, {"code": CODE_CALLS_LIMIT, "desc": "Calls limit has been reached"}),
        (429, {"code": 0, "desc": "Calls limit has been reached"}),
    ],
)
def test_calls_limit_is_not_answered_with_more_calls(
    api: FakeApi,
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    refusal: tuple[int, dict[str, object]],
) -> None:
    calls = 0

    def check(wanted: list[dict[str, str]]) -> tuple[int, dict[str, object]]:
        nonlocal calls
        calls += 1
        return refusal

    monkeypatch.setattr(api, "check", check)
    with pytest.raises(ApiError, match="Calls limit"):
        check_domain(client, [parse_domain(f"n{i}.aa") for i in range(NAMES_PER_CHECK)])
    assert calls == 1


@pytest.mark.parametrize(
    ("reason", "problem"),
    [
        ("Calls limit has been reached", Problem.CALLS_LIMIT),
        ("Registry is busy", Problem.REGISTRY_BUSY),
        ("Registered", None),
        ("Domain name not available", None),
        ("", None),
    ],
)
def test_name_that_was_not_checked_is_not_taken(
    api: FakeApi,
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    reason: str,
    problem: Problem | None,
) -> None:
    """The API says "active" for both, and only the reason tells them apart."""
    api.tlds = [tld("aa", 5, 5)]
    asked = 0

    def check(wanted: list[dict[str, str]]) -> tuple[int, dict[str, object]]:
        nonlocal asked
        asked += 1
        results = [
            {"domain": f"{d['name']}.{d['extension']}", "status": "active", "reason": reason}
            for d in wanted
        ]
        return 200, {"code": 0, "data": {"results": results}}

    monkeypatch.setattr(api, "check", check)
    found = check_domain(client, [parse_domain(f"n{i}.aa") for i in range(12)])
    assert {a.problem for a in found} == {problem}
    assert {a.is_registered for a in found} == {problem is None}
    assert {a.is_unknown for a in found} == {problem is not None}
    # Asking again at once helps with a busy registry, and makes it worse at a limit.
    assert asked == (13 if problem is Problem.REGISTRY_BUSY else 1)
    assert search(client, ["?"], Criteria()) == []
    assert ("about 26" in caplog.text) == (problem is Problem.CALLS_LIMIT)
    assert ("and 16 more" in caplog.text) == (problem is not None)


def test_progress(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5)]
    api.taken = {f"a{i}.aa" for i in range(9)}
    seen: list[Progress] = []
    offers = search(client, ["a#"], Criteria(), on_progress=seen.append)
    assert [(p.checked, p.total) for p in seen] == [(i, 10) for i in range(11)]
    assert [p.offer for p in seen if p.offer] == offers
    assert [str(o.name) for o in offers] == ["a9.aa"]


def test_no_new_checks_after_an_interrupt(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5)]
    seen: list[str] = []

    def interrupt(answer: Availability) -> None:
        seen.append(str(answer.name))
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        check_domain(client, [parse_domain(f"n{i}.aa") for i in range(40)], on_result=interrupt)
    assert len(seen) == 1


def test_one_name_without_answer(
    api: FakeApi, client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5), tld("cc", 5, 5)]
    api.unanswered = {"s2s.bb"}
    assert names(client, ["s2s"], Criteria()) == ["s2s.aa", "s2s.cc"]
    assert "no answer about 1: s2s.bb" in caplog.text
    checked = check_domain(client, [parse_domain("s2s.aa"), parse_domain("s2s.bb")])
    assert [(a.status, a.is_unknown) for a in checked] == [("free", False), ("unknown", True)]


def test_slow_name_is_skipped_after_the_timeout(
    api: FakeApi, client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5)]
    api.slow = {"s2s.bb"}
    started = time.monotonic()
    offers = search(client, ["s2s"], Criteria(), timeout=0.5)
    assert time.monotonic() - started < 5
    assert [str(o.name) for o in offers] == ["s2s.aa"]
    assert "no answer about 1: s2s.bb" in caplog.text


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 3601])
def test_impossible_timeout(api: FakeApi, client: Client, timeout: float) -> None:
    with pytest.raises(InvalidInputError, match="timeout"):
        search(client, ["s2s"], Criteria(), timeout=timeout)
    with pytest.raises(InvalidInputError, match="timeout"):
        check_domain(client, [parse_domain("s2s.aa")], timeout=timeout)
    assert api.logins == 0


def test_no_answer_at_all(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5)]
    api.unanswered = {"s2s.aa", "s2s.bb"}
    with pytest.raises(NoAnswerError):
        search(client, ["s2s"], Criteria())


def test_price_list_is_cached_until_refresh(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5)]
    list_tlds(client)
    api.tlds = [tld("cc", 5, 5)]
    assert [t.name for t in list_tlds(client)] == ["aa", "bb"]
    assert [t.name for t in list_tlds(client, refresh=True)] == ["cc"]


def test_named_extensions_have_live_prices(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5)]
    list_tlds(client)
    api.tlds = [tld("aa", 5, 9)]
    [offer] = search(client, ["s2s"], Criteria(tlds=("aa",)))
    assert str(offer.renew) == "9.00 EUR"


def test_named_extensions_do_not_fill_the_cache(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 5, 5), tld("bb", 5, 5)]
    assert [t.name for t in list_tlds(client, ["bb"])] == ["bb"]
    assert len(list_tlds(client)) == 2


def test_multi_year_prices_are_compared_per_year(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 30, 20, min_years=2), tld("bb", 12, 12)]
    offers = search(client, ["s2s"], Criteria(max_renew=Decimal(15)))
    assert [(o.name.extension, str(o.renew), str(o.first_year)) for o in offers] == [
        ("aa", "10.00 EUR", "15.00 EUR"),
        ("bb", "12.00 EUR", "12.00 EUR"),
    ]


def test_renewal_price_that_is_for_one_year(api: FakeApi, client: Client) -> None:
    api.tlds = [tld("aa", 30, 20, min_years=2), tld("bb", 30, 20, min_years=2)]
    api.renewed_per_year = {"aa"}
    for names in [], ["aa", "bb"], []:  # the last one comes from the cache
        yearly = {t.name: str(t.yearly_renewal) for t in list_tlds(client, names)}
        assert yearly == {"aa": "20.00 EUR", "bb": "10.00 EUR"}


def test_renewal_price_is_unknown_when_its_period_is(
    api: FakeApi, client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    api.tlds = [tld("aa", 30, 20, min_years=2), tld("bb", 12, 12)]
    api.unanswered = {"aa"}
    assert [t.yearly_renewal is None for t in list_tlds(client)] == [True, False]
    assert "renewal price of .aa is unknown" in caplog.text


@pytest.mark.parametrize("results", [[], [{}], [{"domain": "other.aa", "status": "free"}]])
def test_answer_that_is_not_about_the_name(
    api: FakeApi, client: Client, monkeypatch: pytest.MonkeyPatch, results: list[object]
) -> None:
    api.tlds = [tld("aa", 5, 5)]
    right = api.check

    def check(wanted: list[dict[str, str]]) -> tuple[int, dict[str, object]]:
        if wanted[0]["name"] == "odd":
            return 200, {"code": 0, "data": {"results": results}}
        return right(wanted)

    monkeypatch.setattr(api, "check", check)
    odd, good = parse_domain("odd.aa"), parse_domain("good.aa")
    assert [a.status for a in check_domain(client, [odd, good])] == ["unknown", "free"]
    with pytest.raises(UnexpectedResponseError):
        check_domain(client, [odd])
