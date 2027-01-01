"""Commands to find a domain, and to see what an extension costs and asks for."""

import argparse
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal
from typing import Final

from .. import _validate, additional_data, domains, tlds
from ..client import Client
from ..errors import InvalidInputError
from ..search import Criteria, Offer, Progress, TooManyChecksError, search, select_tlds
from .domain import register, settings
from .output import readable, show_json, show_line, show_object
from .stdin import ask, is_yes, words

CLEAR_LINE: Final = "\r\x1b[K"
GETTING_PRICES: Final = "getting the prices"
GETTING_ALL_PRICES: Final = f"{GETTING_PRICES}, this can take 30 seconds"
EXTENSIONS_IN_SUMMARY: Final = 5
PRICE_ORDERS: Final = ("renewal", "first-year", "tld")


@contextmanager
def waiting(text: str, *, is_shown: bool) -> Iterator[None]:
    """Show text on a terminal until the work is done."""
    if not (is_shown and sys.stderr.isatty()):
        yield
        return
    print(text, end="", file=sys.stderr, flush=True)
    try:
        yield
    finally:
        print(CLEAR_LINE, end="", file=sys.stderr, flush=True)


def progress_counter() -> Callable[[Progress], None]:
    """A counter on one line, gone when the search is done. The names come after it, once."""
    free = 0

    def show(progress: Progress) -> None:
        nonlocal free
        free += progress.offer is not None
        is_done = progress.checked == progress.total
        counter = f"checked {progress.checked} of {progress.total}, {free} free"
        print(f"{CLEAR_LINE}{'' if is_done else counter}", end="", file=sys.stderr, flush=True)

    return show


def check_names_option(args: argparse.Namespace) -> None:
    if args.names and args.json:
        raise ValueError("--names and --json are two kinds of output: pass one of them")


def check_register_options(args: argparse.Namespace) -> None:
    """Before the search, so that it is not for nothing."""
    if not args.register:
        if args.owner:
            raise ValueError("--owner is for registering: add --register")
        return
    if not args.owner:
        raise ValueError("--register needs --owner; openprovider contacts lists the handles")
    if args.names:
        raise ValueError("--register shows what the names cost, so it does not go with --names")
    if args.json or not sys.stdin.isatty():
        raise ValueError("--register asks what to register, so it needs a terminal and no --json")
    settings(args)


def summary(offers: Sequence[Offer], shown: int) -> Iterator[str]:
    """What to know after a long table, whose best lines have scrolled away."""
    count = f"{len(offers)} free" + (f", {shown} shown" if shown < len(offers) else "")
    yield count + (", cheapest renewal first" if shown > 1 else "")
    # Offers come cheapest renewal first, so the extensions do too.
    names = Counter((o.tld.name, o.renew) for o in offers if o.renew)
    if len(names) > 1:
        cheapest = list(names.items())[:EXTENSIONS_IN_SUMMARY]
        yield "cheapest renewal: " + ", ".join(
            f".{tld} {renew} ({n} {'name' if n == 1 else 'names'})" for (tld, renew), n in cheapest
        )


def describe_price(offer: Offer) -> str:
    renewal = f"renewal {offer.renew} a year" if offer.renew else "renewal unknown"
    years = f", min. {offer.tld.min_years} years" if offer.tld.min_years > 1 else ""
    return f"first year {offer.first_year}, {renewal}{years}"


def choose(offers: Sequence[Offer]) -> list[Offer]:
    """The free names you want to register."""
    if len(offers) == 1:
        question = f"Register {offers[0].name} ({describe_price(offers[0])})? [y/N] "
        return list(offers) if is_yes(ask(question)) else []
    by_name = {str(o.name): o for o in offers}
    answer = ask("Register which? Type the domain names, or Enter for none: ")
    wanted = dict.fromkeys(answer.lower().split())
    if wrong := [name for name in wanted if name not in by_name]:
        raise ValueError(f"not in the list, so nothing was registered: {' '.join(wrong)}")
    return [by_name[name] for name in wanted]


def cmd_search(client: Client, args: argparse.Namespace) -> None:
    check_names_option(args)
    check_register_options(args)
    criteria = Criteria(
        tlds=tuple(args.tld),
        max_tld_length=None if args.tld else args.max_tld_length,
        max_renew=args.max_renew,
        max_first_year=args.max_first_year,
        include_premium=args.premium,
    )
    patterns = words(args.patterns)
    is_for_people = not (args.json or args.names)
    # The prices of the extensions in --tld take only a second.
    is_slow = not args.tld and (args.refresh or not tlds.is_price_list_cached(client))
    try:
        with waiting(GETTING_PRICES, is_shown=is_for_people and is_slow):
            offers = search(
                client,
                patterns,
                criteria,
                args.max_checks,
                refresh=args.refresh,
                timeout=args.timeout,
                on_progress=progress_counter() if is_for_people and sys.stderr.isatty() else None,
            )
    except TooManyChecksError as e:
        raise ValueError(f"{e}, or allow more with --max-checks") from e
    found = offers
    offers = found[: args.limit]
    if args.json:
        return show_json(
            [
                {
                    "domain": str(o.name),
                    "first_year": str(o.first_year.amount),
                    "renew": str(o.renew.amount) if o.renew else None,
                    "currency": o.first_year.currency,
                    "min_years": o.tld.min_years,
                    "is_premium": o.is_premium,
                    "restrictions": o.tld.restrictions,
                }
                for o in offers
            ]
        )
    if args.names:
        for o in offers:
            show_line(str(o.name))
        return
    if offers:
        show_line(f"{'DOMAIN':25} {'RENEWAL/YR':>14} {'FIRST YEAR':>14}")
    for o in offers:
        notes = ["premium"] if o.is_premium else []
        if o.tld.min_years > 1:
            notes.append(f"min. {o.tld.min_years} years")
        renewal = o.renew or "unknown"
        show_line(
            f"{o.name!s:25} {renewal!s:>14} {o.first_year!s:>14}  {', '.join(notes)}".rstrip()
            + readable(o.name)
        )
    restricted = {o.tld.name: o.tld.restrictions for o in offers if o.tld.restrictions}
    if restricted:
        print("\nConditions:")
    for name, restrictions in restricted.items():
        show_line(f"  .{name}: {' '.join(restrictions)}")
    for line in summary(found, len(offers)):
        show_line(line, sys.stderr)
    if args.register and offers:
        for offer in choose(offers):
            print(f"\n{offer.name}: {describe_price(offer)}", file=sys.stderr)
            register(client, args, str(offer.name), offer.tld.min_years)


def cmd_check(client: Client, args: argparse.Namespace) -> None:
    check_names_option(args)
    wanted = [domains.parse_domain(d) for d in words(args.domains)]
    rows = domains.check_domain(client, wanted, timeout=args.timeout)
    if args.json:
        return show_json(
            [
                {
                    "domain": str(a.name),
                    "status": a.status,
                    "price": str(a.price.amount) if a.price else None,
                    "currency": a.price.currency if a.price else None,
                    "is_premium": a.is_premium,
                    "reason": a.reason,
                    "problem": a.problem,
                }
                for a in rows
            ]
        )
    if args.names:
        for a in rows:
            if a.is_free:
                show_line(str(a.name))
        unknown = sum(a.problem is not None for a in rows)
        if unknown:
            show_line(f"{unknown} not checked; leave out --names to see why", sys.stderr)
        return
    for a in rows:
        notes = f"{'premium ' if a.is_premium else ''}{a.reason}{readable(a.name)}"
        show_line(f"{a.name!s:35} {a.status:10} {a.price or ''!s:>12}  {notes}")


def describe_quote(domain: str, quote: domains.Quote) -> str:
    premium = "  (premium)" if quote.is_premium else ""
    return f"{domain}: renewal {quote.renew} a year, first year {quote.register}{premium}"


def extension_quotes(client: Client, names: Sequence[str]) -> dict[str, domains.Quote]:
    """The normal prices of extensions, by name with a dot in front."""
    found = {t.name: t for t in tlds.list_tlds(client, names)} if names else {}
    quotes = {}
    for name in names:
        tld = found.get(name)
        if tld is None or tld.member_price is None or tld.yearly_renewal is None:
            raise InvalidInputError(f"no price for the extension .{name}")
        first_year = tld.member_price.per_year(tld.min_years)
        quotes[f".{name}"] = domains.Quote(first_year, tld.yearly_renewal, is_premium=False)
    return quotes


def cmd_price(client: Client, args: argparse.Namespace) -> None:
    # "li" and ".co.uk" are extensions; "co.uk" would be the name "co" in .uk.
    names = [
        w.lower() if "." in w.lstrip(".") and w[0] != "." else f".{_validate.extension(w)}"
        for w in words(args.domains)
    ]
    normal = extension_quotes(client, [n[1:] for n in names if n.startswith(".")])
    quotes = {n: normal.get(n) or domains.get_quote(client, n) for n in names}
    if args.json:
        return show_json(
            [
                {
                    "domain": domain,
                    "renew": str(q.renew.amount),
                    "first_year": str(q.register.amount),
                    "currency": q.renew.currency,
                    "is_premium": q.is_premium,
                }
                for domain, q in quotes.items()
            ]
        )
    for domain, quote in quotes.items():
        show_line(describe_quote(domain, quote) + readable(domain))


def tld_as_json(tld: tlds.Tld) -> dict[str, object]:
    price = tld.renew_price or tld.member_price
    return {
        "tld": tld.name,
        "renew": str(tld.yearly_renewal.amount) if tld.yearly_renewal else None,
        "first_year": str(tld.yearly_first.amount) if tld.yearly_first else None,
        "currency": price.currency if price else None,
        "min_years": tld.min_years,
        "restrictions": tld.restrictions,
    }


def cmd_prices(client: Client, args: argparse.Namespace) -> None:
    with waiting(GETTING_ALL_PRICES, is_shown=not args.json):
        found = tlds.list_tlds(client, refresh=True)
    criteria = Criteria(max_tld_length=args.max_tld_length, max_renew=args.max_renew)
    # Cheapest renewal first, which stays the order of extensions with the same first year.
    shown = select_tlds(found, criteria)
    if args.sort == "tld":
        shown.sort(key=lambda t: t.name)
    elif args.sort == "first-year":
        shown.sort(key=lambda t: t.yearly_first.amount if t.yearly_first else Decimal("Infinity"))
    shown = shown[: args.limit]
    if args.json:
        return show_json([tld_as_json(t) for t in shown])
    show_line(f"{'EXTENSION':25} {'RENEWAL/YR':>14} {'FIRST YEAR':>14}")
    for t in shown:
        years = f"min. {t.min_years} years" if t.min_years > 1 else ""
        renewal, first = t.yearly_renewal or "unknown", t.yearly_first or "unknown"
        show_line(
            f"{'.' + t.name:25} {renewal!s:>14} {first!s:>14}  {years}".rstrip() + readable(t.name)
        )
    show_line(f"{len(shown)} of {len(found)} extensions, sorted on {args.sort}", sys.stderr)


def cmd_tld(client: Client, args: argparse.Namespace) -> None:
    show_object(tlds.get_tld(client, args.tld), as_json=args.json)


def show_requirements(title: str, found: Sequence[additional_data.Specification]) -> None:
    show_line(f"{title}:" if found else f"{title}: nothing extra")
    for r in found:
        note = "required" if r.required else "optional"
        show_line(f"  {r.name} ({note}) {r.description}".rstrip())
        for value, meaning in r.options.items():
            show_line(f"    {value}" + (f": {meaning}" if meaning != value else ""))


def cmd_requirements(client: Client, args: argparse.Namespace) -> None:
    for_domain = additional_data.get_additional_data(client, args.tld, args.operation)
    for_owner = additional_data.get_customer_additional_data(client, args.tld)
    if args.json:
        return show_json(
            {
                "domain": [asdict(r) for r in for_domain],
                "owner": [asdict(r) for r in for_owner],
            }
        )
    show_requirements("With the domain (--data)", for_domain)
    show_requirements("On the owner's contact handle", for_owner)
