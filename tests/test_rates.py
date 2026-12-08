"""The rate of an entry is the rate in effect on its date (spec 7.1)."""

from datetime import date
from decimal import Decimal

from dullroar_invoicing import db, settings, store


def _rate(con, entry_id):
    row = con.execute(
        "SELECT hourly_rate, amount FROM priced_entries WHERE id = ?", [entry_id]
    ).fetchone()
    assert row is not None
    return row


def test_rate_before_and_after_a_rate_change(data_root, today):
    con = db.connect(data_root, today)
    rows = con.execute(
        "SELECT date, hourly_rate, amount FROM priced_entries "
        "WHERE client = 'acme' AND date IN (DATE '2026-06-30', DATE '2026-07-01') ORDER BY date"
    ).fetchall()
    assert rows == [
        (date(2026, 6, 30), Decimal("170.00"), Decimal("510.00")),
        (date(2026, 7, 1), Decimal("190.00"), Decimal("475.00")),
    ]


def test_rate_and_amount_are_decimal(data_root, today):
    con = db.connect(data_root, today)
    rate, amount = _rate(con, "a2b3c4d5")
    assert isinstance(rate, Decimal)
    assert isinstance(amount, Decimal)


def test_entry_before_the_first_rate_row_has_null_rate(data_root, today):
    time_file = data_root / settings.INVOICING_DIR / "time" / "2026.csv"
    store.append_rows(
        time_file,
        settings.TIME_HEADER,
        [
            {
                "id": "early234",
                "date": "2026-07-31",
                "client": "beta",
                "hours": "1.0",
                "description": "Meetings: Sample early entry.",
                "invoice_id": "",
            }
        ],
    )
    con = db.connect(data_root, today)
    assert _rate(con, "early234") == (None, None)
    # The first rate row of the client starts on the next day.
    assert _rate(con, "j2k3m4n5")[0] == Decimal("180.00")


def test_each_client_uses_its_own_rates(data_root, today):
    con = db.connect(data_root, today)
    rows = con.execute(
        "SELECT DISTINCT client, hourly_rate FROM priced_entries "
        "WHERE date >= DATE '2026-08-01' ORDER BY client"
    ).fetchall()
    assert rows == [("acme", Decimal("190.00")), ("beta", Decimal("180.00"))]
