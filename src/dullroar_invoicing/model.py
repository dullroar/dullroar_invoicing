"""Data classes of the invoicing app.

Money fields use `Decimal`. Dates use `datetime.date`. All classes are frozen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

CADENCES = ("monthly", "pay_periods")
LAYOUTS = ("direct", "agency")
INVOICE_STATUSES = ("final", "void")
INVOICE_SOURCES = ("app", "import")


def _need_decimal(owner: object, **fields: object) -> None:
    """Refuse a float (or any other type) in a money or hours field."""
    for name, value in fields.items():
        if value is not None and not isinstance(value, Decimal):
            kind = type(value).__name__
            raise TypeError(f"{type(owner).__name__}.{name} must be a Decimal, not {kind}")


@dataclass(frozen=True)
class Category:
    """A time category. `name` is the plural form that the output uses."""

    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class BillTo:
    """The party that gets the invoice when it is not the client (`agency` layout)."""

    name: str
    address_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class Client:
    key: str
    name: str
    cadence: str
    layout: str
    pdf_folder: str
    file_label: str
    for_line: str
    active: bool = True
    number_start: int = 1
    bill_to: BillTo | None = None


@dataclass(frozen=True)
class Me:
    """The owner of the business. The real values are only in the data root."""

    name: str
    address_lines: tuple[str, ...] = ()
    phone: str = ""
    email: str = ""
    tax_id_note: str = ""


@dataclass(frozen=True)
class TimeEntry:
    id: str
    date: date
    client: str
    hours: Decimal
    description: str
    invoice_id: str | None = None

    def __post_init__(self) -> None:
        _need_decimal(self, hours=self.hours)


@dataclass(frozen=True)
class Invoice:
    """The header of an invoice: one row of `invoices.csv`."""

    invoice_id: str
    client: str
    number: int | None
    invoice_date: date
    period_start: date
    period_end: date
    hours: Decimal
    rate: Decimal | None
    amount: Decimal
    pdf_path: str
    sent_date: date | None = None
    paid_date: date | None = None
    status: str = "final"
    source: str = "app"

    def __post_init__(self) -> None:
        _need_decimal(self, hours=self.hours, rate=self.rate, amount=self.amount)


@dataclass(frozen=True)
class InvoiceLine:
    """One line of an invoice: all the work of one day."""

    date: date
    hours: Decimal
    description: str
    rate: Decimal
    amount: Decimal

    def __post_init__(self) -> None:
        _need_decimal(self, hours=self.hours, rate=self.rate, amount=self.amount)


@dataclass(frozen=True)
class PayPeriod:
    period_start: date
    period_end: date
    pay_date: date
