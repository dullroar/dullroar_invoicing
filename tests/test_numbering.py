"""Tests of the invoice numbers in `invoicing.py`. Only fake data."""

from datetime import date

import pytest

from dullroar_invoicing import db, invoicing, settings, store
from dullroar_invoicing.config import load_config
from dullroar_invoicing.invoicing import InvoiceError

START = date(2026, 11, 15)
END = date(2026, 11, 25)


def _row(invoice_id, client, number, status="final"):
    return {
        "invoice_id": invoice_id,
        "client": client,
        "number": "" if number is None else str(number),
        "invoice_date": "2026-03-01",
        "period_start": "2026-02-01",
        "period_end": "2026-02-28",
        "hours": "1.0",
        "rate": "180.00",
        "amount": "180.00",
        "pdf_path": f"Example/2026/{invoice_id}.pdf",
        "sent_date": "2026-03-01",
        "paid_date": "",
        "status": status,
        "source": "import",
    }


@pytest.fixture
def config(data_root):
    return load_config(data_root / "Invoicing" / "config.yaml")


@pytest.fixture
def connect(data_root, today):
    """Write the given rows as `invoices.csv` and return a new connection."""
    connections = []

    def make(rows=None):
        if rows is not None:
            # DuckDB holds a CSV file open until the connection closes. Windows
            # cannot replace an open file, so close the old connections first.
            for old in connections:
                old.close()
            path = data_root / "Invoicing" / "invoices.csv"
            store.atomic_write_csv(path, settings.INVOICES_HEADER, rows)
        con = db.connect(data_root, today)
        connections.append(con)
        return con

    yield make
    for con in connections:
        con.close()


def test_sample_history(connect, config):
    con = connect()
    assert invoicing.next_number(con, config, "beta") == 3
    assert invoicing.next_number(con, config, config.clients["beta"]) == 3


def test_duplicates_and_gaps(connect, config):
    rows = [_row(f"aaaaaaa{n}", "beta", n) for n in (2, 5)]
    rows += [_row("bbbbbbb2", "beta", 1), _row("bbbbbbb3", "beta", 2)]
    assert invoicing.next_number(connect(rows), config, "beta") == 6


def test_unnumbered_history_gives_number_start(connect, config):
    rows = [_row("ccccccc2", "acme", None), _row("ccccccc3", "acme", None)]
    rows.append(_row("ccccccc4", "beta", 7))
    con = connect(rows)
    assert config.clients["acme"].number_start == 1
    assert invoicing.next_number(con, config, "acme") == 1


def test_no_history_gives_number_start(connect, config):
    assert invoicing.next_number(connect([]), config, "acme") == 1


def test_other_client_is_not_counted(connect, config):
    rows = [_row("ddddddd2", "beta", 9), _row("ddddddd3", "acme", 4)]
    assert invoicing.next_number(connect(rows), config, "acme") == 5


def test_void_number_is_never_reused(connect, config):
    rows = [_row("eeeeeee2", "beta", 1), _row("eeeeeee3", "beta", 2)]
    rows.append(_row("eeeeeee4", "beta", 3, "void"))
    assert invoicing.next_number(connect(rows), config, "beta") == 4
    assert (
        invoicing.next_number(connect([_row("eeeeeee5", "beta", 1, "void")]), config, "beta") == 2
    )


def test_unknown_client(connect, config):
    with pytest.raises(InvoiceError, match="Unknown client"):
        invoicing.next_number(connect(), config, "nobody")


def test_override_that_exists_is_rejected(connect, config):
    con = connect()
    with pytest.raises(InvoiceError, match="number 2 already exists"):
        invoicing.build_draft(con, config, "beta", START, END, END, number=2)


def test_override_of_other_client_number_is_accepted(connect, config):
    con = connect([_row("fffffff2", "acme", 12)])
    assert invoicing.build_draft(con, config, "beta", START, END, END, number=12).number == 12


def test_override_of_void_number_is_accepted(connect, config):
    con = connect([_row("ggggggg2", "beta", 1), _row("ggggggg3", "beta", 2, "void")])
    assert not invoicing.number_in_use(con, "beta", 2)
    assert invoicing.number_in_use(con, "beta", 1)
    assert invoicing.build_draft(con, config, "beta", START, END, END, number=2).number == 2


def test_override_with_gap_is_accepted(connect, config):
    assert invoicing.build_draft(connect(), config, "beta", START, END, END, number=40).number == 40


@pytest.mark.parametrize("bad", [0, -1, True, "3"])
def test_override_must_be_a_positive_integer(connect, config, bad):
    with pytest.raises(InvoiceError, match="integer of 1 or more"):
        invoicing.build_draft(connect(), config, "beta", START, END, END, number=bad)
