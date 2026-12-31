"""Contact handles: the people and companies that domains are registered to.

The API calls these customers. What it calls contacts are the users who can log in to
the Openprovider account; for those see api.contacts.
"""

import re
from dataclasses import dataclass, field
from typing import Final

from . import _validate, api
from ._json import JsonObject, get_object, get_str, given
from .client import Change, Client
from .errors import InvalidInputError

ITALY: Final = "+39"
REQUIRED: Final = ("email", "phone", "street", "number", "zipcode", "city", "country")
"""Details that a new contact must have."""


@dataclass(frozen=True)
class Customer:
    """A contact handle. The full API response is in raw."""

    handle: str
    company: str
    name: str
    email: str
    raw: JsonObject = field(repr=False, compare=False)


@dataclass(frozen=True, kw_only=True)
class Details:
    """What can be changed on a contact. None leaves a field as it is."""

    email: str | None = None
    phone: str | None = None
    """Country, area and number, as in "+31 20 1234567"."""
    street: str | None = None
    number: str | None = None
    suffix: str | None = None
    zipcode: str | None = None
    city: str | None = None
    state: str | None = None
    country: str | None = None
    """Two-letter code."""
    vat: str | None = None
    registration_number: str | None = None
    """Number in the company register."""
    comments: str | None = None

    def __post_init__(self) -> None:
        if self.email is not None:
            _validate.email(self.email)
        if self.phone is not None:
            parse_phone(self.phone)
        if self.country is not None:
            _validate.country(self.country)
        for name in ("street", "number", "zipcode", "city"):
            value = getattr(self, name)
            if value is not None:
                _validate.text(value, name)
        for name in ("suffix", "state", "vat", "registration_number"):
            value = getattr(self, name)
            if value:  # empty clears the field
                _validate.text(value, name.replace("_", " "))
        if self.comments is not None:  # the only one that may have several lines
            for line in self.comments.splitlines():
                _validate.printable(line.replace("\t", " "), "comments")


def _parse(raw: JsonObject) -> Customer:
    name = get_object(raw, "name")
    parts = (get_str(name, key) for key in ("first_name", "prefix", "last_name"))
    return Customer(
        handle=get_str(raw, "handle"),
        company=get_str(raw, "company_name"),
        name=" ".join(p for p in parts if p),
        email=get_str(raw, "email"),
        raw=raw,
    )


def list_customers(client: Client) -> list[Customer]:
    return [_parse(r) for r in api.customers.list_customers(client, with_additional_data=True)]


def get_customer(client: Client, handle: str) -> Customer:
    return _parse(
        api.customers.get_customer(client, _validate.handle(handle), with_additional_data=True)
    )


def create_customer(
    first_name: str, last_name: str, details: Details, company: str | None = None
) -> Change:
    """Add a contact. Applying the change returns its handle."""
    _validate.text(first_name, "first name")
    _validate.text(last_name, "last name")
    if company is not None:
        _validate.printable(company, "company")
    missing = [name for name in REQUIRED if not getattr(details, name)]
    if missing:
        raise InvalidInputError(f"missing: {', '.join(missing)}")
    names = {"name": {"first_name": first_name, "last_name": last_name}, "company_name": company}
    return Change("POST", "customers", given({**names, **_body(details, {})}))


def update_customer(contact: Customer, details: Details) -> Change:
    """Change a contact in place, for every domain that uses it.

    The API cannot change the name or company: create a new contact for that.
    """
    body = given(_body(details, contact.raw))
    if not body:
        raise InvalidInputError("nothing to change")
    return Change("PUT", f"customers/{_validate.handle(contact.handle)}", body)


def delete_customer(contact: Customer) -> Change:
    """Remove a contact. The API refuses while a domain uses it."""
    return api.customers.delete_customer(_validate.handle(contact.handle))


@dataclass(frozen=True)
class EmailVerification:
    """Whether the email address of a domain's owner is verified. The full response is in raw."""

    domain: str
    status: str
    email: str
    raw: JsonObject = field(repr=False, compare=False)


def list_domain_email_verifications(client: Client) -> list[EmailVerification]:
    """One for each domain that needs it."""
    return [
        EmailVerification(get_str(v, "domain"), get_str(v, "status"), get_str(v, "email"), v)
        for v in api.customers.list_domain_email_verifications(client)
    ]


def restart_email_verification(email: str) -> Change:
    """Send the verification email again."""
    return api.customers.restart_email_verification(email=_validate.email(email))


def _body(details: Details, current: JsonObject) -> JsonObject:
    address = given(
        {
            "street": details.street,
            "number": details.number,
            "suffix": details.suffix,
            "zipcode": details.zipcode,
            "city": details.city,
            "state": details.state,
            "country": None if details.country is None else _validate.country(details.country),
        }
    )
    additional_data = given({"company_registration_number": details.registration_number})
    return {
        "email": details.email,
        "phone": None if details.phone is None else parse_phone(details.phone),
        "address": _merged(current, "address", address),
        "vat": details.vat,
        "additional_data": _merged(current, "additional_data", additional_data),
        "comments": details.comments,
    }


def _merged(current: JsonObject, key: str, new: JsonObject) -> JsonObject | None:
    """Nested objects are sent whole, so that the values that stay are not lost."""
    return {**get_object(current, key), **new} if new else None


def parse_phone(text: str) -> JsonObject:
    """Split "+31 20 1234567" into the parts the API wants."""
    match = re.fullmatch(r"(\+\d{1,3})[ .-](\d+)[ .-](\d[\d -]*)", text.strip(), re.ASCII)
    if not match:
        raise InvalidInputError(f'write the phone number as "+31 20 1234567", not {text!r}')
    country, area, subscriber = match.groups()
    if country != ITALY:  # the only place where the 0 stays in international numbers
        area = area.removeprefix("0")
    if not area:
        raise InvalidInputError(f"no area code in {text!r}")
    return {
        "country_code": country,
        "area_code": area,
        "subscriber_number": re.sub(r"\D", "", subscriber),
    }
