"""Prices. The API reports them excluding VAT."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from ._json import get_object, get_str
from .errors import UnexpectedResponseError

CENT: Final = Decimal("0.01")


@dataclass(frozen=True)
class Price:
    amount: Decimal
    currency: str

    def per_year(self, years: int) -> "Price":
        """This price for a period of years, as a yearly price rounded to cents."""
        return Price((self.amount / years).quantize(CENT), self.currency)

    def with_vat(self, percentage: Decimal) -> "Price":
        return Price((self.amount * (1 + percentage / 100)).quantize(CENT), self.currency)

    def __str__(self) -> str:
        return f"{self.amount:.2f} {self.currency}"


def parse_price(group: Mapping[str, object]) -> Price | None:
    """The price in the account's own currency, or None when the API has none."""
    price = get_object(group, "reseller")
    amount = price.get("price")
    if amount is None:
        return None
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        raise UnexpectedResponseError(f"not a price: {amount!r}")
    value = Decimal(str(amount))
    if not value.is_finite() or value < 0:
        raise UnexpectedResponseError(f"not a price: {amount!r}")
    return Price(value, get_str(price, "currency"))
