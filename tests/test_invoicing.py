"""Tests of `invoicing`: build, preview, finalize, void, sent and paid.

Only the fake data of `sample-data/`.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from dullroar_invoicing import db, invoicing, settings, store
from dullroar_invoicing.config import load_config
from dullroar_invoicing.invoicing import InvoiceError
from dullroar_invoicing.model import Invoice, InvoiceLine


@pytest.fixture
def config(data_root):
    return load_config(data_root / "Invoicing" / "config.yaml")


@pytest.fixture
def con(data_root, today):
    connection = db.connect(data_root, today)
    yield connection
    connection.close()


def _add_time(data_root, rows):
    """Add rows `(id, date, client, hours, description)` to `time/2026.csv`."""
    path = data_root / "Invoicing" / "time" / "2026.csv"
    names = ("id", "date", "client", "hours", "description")
    new = [dict(zip(names, row, strict=True), invoice_id="") for row in rows]
    store.append_rows(path, settings.TIME_HEADER, new)


def _all_decimal(draft):
    values = [draft.hours, draft.amount]
    for line in draft.lines:
        values += [line.hours, line.rate, line.amount]
    return all(isinstance(value, Decimal) for value in values)


def test_two_entries_on_one_day_give_one_line(con, config):
    draft = invoicing.build_draft(
        con, config, "beta", date(2026, 11, 15), date(2026, 11, 25), date(2026, 11, 25)
    )
    assert isinstance(draft, Invoice)
    assert [line.date for line in draft.lines] == [
        date(2026, 11, 16),
        date(2026, 11, 17),
        date(2026, 11, 24),
    ]
    merged = draft.lines[1]
    assert isinstance(merged, InvoiceLine)
    assert merged.hours == Decimal("3.5")
    assert merged.description == (
        "Meetings: Sample planning. Analyses: Sample ticket 1004, sample column C."
    )
    assert merged.rate == Decimal("180.00")
    assert merged.amount == Decimal("630.00")


def test_header_of_a_draft(con, config):
    draft = invoicing.build_draft(
        con, config, "beta", date(2026, 11, 15), date(2026, 11, 25), date(2026, 11, 25)
    )
    assert draft.client == "beta"
    assert draft.number == 3
    assert draft.invoice_date == date(2026, 11, 25)
    assert (draft.period_start, draft.period_end) == (date(2026, 11, 15), date(2026, 11, 25))
    assert draft.hours == Decimal("9.0")
    assert draft.rate == Decimal("180.00")
    assert draft.amount == Decimal("1620.00")
    assert draft.amount == sum(line.amount for line in draft.lines)
    assert draft.pdf_path == "Beta Agency/2026/2026-11-25 - BETA Invoice.pdf"
    assert (draft.status, draft.source) == ("final", "app")
    assert draft.sent_date is None and draft.paid_date is None
    assert draft.entry_ids == ("k4m5n6p7", "q8r9s2t3", "u4v5w6x7", "c5d6e7f8")
    assert len(draft.invoice_id) == 8
    assert draft.invoice_id not in ("n7w4hq2c", "p3x8km5d")
    assert _all_decimal(draft)


def test_same_category_on_one_day_is_joined(con, config, data_root):
    _add_time(data_root, [("m2m2m2m2", "2026-11-24", "beta", "0.5", "Meeting: Sample retro.")])
    draft = invoicing.build_draft(
        con, config, "beta", date(2026, 11, 24), date(2026, 11, 24), date(2026, 11, 25)
    )
    assert len(draft.lines) == 1
    assert draft.lines[0].hours == Decimal("3.0")
    assert draft.lines[0].description == (
        "Meetings: Sample standup; Sample retro. Discussions: Sample backlog."
    )


def test_mixed_rate_invoice(con, config):
    draft = invoicing.build_draft(
        con, config, "acme", date(2026, 6, 30), date(2026, 7, 1), date(2026, 7, 2)
    )
    assert [(line.date, line.rate, line.amount) for line in draft.lines] == [
        (date(2026, 6, 30), Decimal("170.00"), Decimal("510.00")),
        (date(2026, 7, 1), Decimal("190.00"), Decimal("475.00")),
    ]
    assert draft.rate is None
    assert draft.hours == Decimal("5.5")
    assert draft.amount == Decimal("985.00")
    assert draft.number == 1


def test_cent_rounding(con, config, data_root):
    _add_time(
        data_root,
        [
            ("r2r2r2r2", "2026-12-01", "acme", "0.33", "Analyses: Sample check."),
            ("r3r3r3r3", "2026-12-02", "acme", "0.01", "Analyses: Sample check."),
            ("r4r4r4r4", "2026-12-03", "acme", "0.17", "Analyses: Sample check."),
        ],
    )
    draft = invoicing.build_draft(
        con, config, "acme", date(2026, 12, 1), date(2026, 12, 31), date(2026, 12, 31)
    )
    # 0.33 x 190.00 = 62.70. 0.01 x 190.00 = 1.90. 0.17 x 190.00 = 32.30.
    assert [line.amount for line in draft.lines] == [
        Decimal("62.70"),
        Decimal("1.90"),
        Decimal("32.30"),
    ]
    assert draft.amount == Decimal("96.90")
    assert _all_decimal(draft)


def test_half_cent_rounds_up(con, config, data_root):
    data_root.joinpath("Invoicing", "rates.csv").write_text(
        "client,effective_from,hourly_rate\nacme,2025-06-01,171.50\n", encoding="utf-8"
    )
    _add_time(data_root, [("h2h2h2h2", "2026-12-01", "acme", "0.01", "Analyses: Sample.")])
    draft = invoicing.build_draft(
        con, config, "acme", date(2026, 12, 1), date(2026, 12, 1), date(2026, 12, 1)
    )
    # 0.01 x 171.50 = 1.715. `ROUND_HALF_UP` gives 1.72.
    assert draft.lines[0].amount == Decimal("1.72")
    assert invoicing.to_cents(Decimal("0.125")) == Decimal("0.13")
    assert invoicing.to_cents(Decimal("0.135")) == Decimal("0.14")


def test_period_limits_are_included_and_billed_entries_are_not(con, config):
    draft = invoicing.build_draft(
        con, config, "acme", date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 25)
    )
    assert draft.entry_ids == ("b3c4d5e6", "f7g8h9j2")
    # The beta entries of August and September are billed.
    with pytest.raises(InvoiceError, match="no unbilled time entries"):
        invoicing.build_draft(
            con, config, "beta", date(2026, 8, 1), date(2026, 9, 30), date(2026, 9, 30)
        )


def test_zero_entries_is_an_error(con, config):
    with pytest.raises(InvoiceError, match="no unbilled time entries"):
        invoicing.build_draft(
            con, config, "acme", date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 1)
        )


def test_entry_without_rate_is_an_error_that_lists_the_entries(con, config, data_root):
    _add_time(
        data_root,
        [
            ("n2n2n2n2", "2026-07-20", "beta", "1.0", "Meetings: Sample early."),
            ("n3n3n3n3", "2026-07-21", "beta", "2.0", "Meetings: Sample early."),
        ],
    )
    with pytest.raises(InvoiceError) as caught:
        invoicing.build_draft(
            con, config, "beta", date(2026, 7, 1), date(2026, 11, 25), date(2026, 11, 25)
        )
    message = str(caught.value)
    assert "no rate" in message
    assert "n2n2n2n2 (2026-07-20)" in message
    assert "n3n3n3n3 (2026-07-21)" in message
    assert "k4m5n6p7" not in message


def test_start_after_end_is_an_error(con, config):
    with pytest.raises(InvoiceError, match="is after"):
        invoicing.build_draft(
            con, config, "beta", date(2026, 11, 25), date(2026, 11, 15), date(2026, 11, 25)
        )


def test_unknown_client(con, config):
    with pytest.raises(InvoiceError, match="Unknown client"):
        invoicing.build_draft(
            con, config, "nobody", date(2026, 11, 1), date(2026, 11, 25), date(2026, 11, 25)
        )


def test_client_object_is_accepted(con, config):
    draft = invoicing.build_draft(
        con,
        config,
        config.clients["acme"],
        date(2026, 11, 1),
        date(2026, 11, 25),
        date(2026, 12, 1),
    )
    assert draft.client == "acme"
    assert draft.pdf_path == "Acme Example/2026/2026-12-01 - ACME Invoice.pdf"
    assert len(draft.lines) == 3


# --- Preview, finalize, void, sent, paid ---------------------------------------

BETA_PDF = "Beta Agency/2026/2026-11-25 - BETA Invoice.pdf"
BETA_ENTRIES = ("k4m5n6p7", "q8r9s2t3", "u4v5w6x7", "c5d6e7f8")


def conftest_sample():
    """Return the folder of the sample data. No test changes it."""
    return Path(__file__).resolve().parent.parent / "sample-data"


def _snapshot(data_root):
    """Return the content of each file of the data root."""
    return {
        path.relative_to(data_root).as_posix(): path.read_bytes()
        for path in sorted(data_root.rglob("*"))
        if path.is_file()
    }


def _beta_draft(con, config, invoice_date=None):
    day = invoice_date or date(2026, 11, 25)
    return invoicing.build_draft(con, config, "beta", date(2026, 11, 15), date(2026, 11, 25), day)


def _invoice_rows(data_root):
    return store.read_rows(data_root / "Invoicing" / "invoices.csv", settings.INVOICES_HEADER)


def _time_rows(data_root):
    return store.read_rows(data_root / "Invoicing" / "time" / "2026.csv", settings.TIME_HEADER)


def _stamps(data_root, ids=BETA_ENTRIES):
    return {row["id"]: row["invoice_id"] for row in _time_rows(data_root) if row["id"] in ids}


def test_finalize_writes_the_pdf_the_row_and_the_stamps(con, config, data_root):
    from test_pdf import read_back

    draft = _beta_draft(con, config)
    time_before = _time_rows(data_root)

    final = invoicing.finalize(data_root, config, draft)

    target = data_root / "Beta Agency" / "2026" / "2026-11-25 - BETA Invoice.pdf"
    assert target.is_file()
    assert [path.name for path in target.parent.iterdir()] == [target.name]
    rows, text = read_back(target)
    assert "INVOICE NUMBER 3" in text
    assert "INVOICE DATE 11/25/2026" in text
    assert "DRAFT" not in text
    assert rows[-1] == ["", "PAY THIS AMOUNT", "", "$1,620.00"]
    assert len(rows) == 1 + 3 + 4

    assert _invoice_rows(data_root)[:2] == _invoice_rows(conftest_sample())
    assert _invoice_rows(data_root)[2] == {
        "invoice_id": draft.invoice_id,
        "client": "beta",
        "number": "3",
        "invoice_date": "2026-11-25",
        "period_start": "2026-11-15",
        "period_end": "2026-11-25",
        "hours": "9.0",
        "rate": "180.00",
        "amount": "1620.00",
        "pdf_path": BETA_PDF,
        "sent_date": "2026-11-25",
        "paid_date": "",
        "status": "final",
        "source": "app",
    }
    assert (final.sent_date, final.status, final.source) == (date(2026, 11, 25), "final", "app")

    assert _stamps(data_root) == dict.fromkeys(BETA_ENTRIES, draft.invoice_id)
    for old, new in zip(time_before, _time_rows(data_root), strict=True):
        if old["id"] in BETA_ENTRIES:
            assert new == {**old, "invoice_id": draft.invoice_id}
        else:
            assert new == old

    # The entries are billed now. The next number is 4.
    assert invoicing.next_number(con, config, "beta") == 4
    with pytest.raises(InvoiceError, match="no unbilled time entries"):
        _beta_draft(con, config, invoice_date=date(2026, 11, 26))


def test_finalize_mixed_rate_writes_an_empty_rate(con, config, data_root):
    draft = invoicing.build_draft(
        con, config, "acme", date(2026, 6, 30), date(2026, 7, 1), date(2026, 7, 2)
    )
    invoicing.finalize(data_root, config, draft)
    row = _invoice_rows(data_root)[-1]
    assert (row["rate"], row["hours"], row["amount"]) == ("", "5.5", "985.00")
    assert row["pdf_path"] == "Acme Example/2026/2026-07-02 - ACME Invoice.pdf"
    assert (data_root / row["pdf_path"]).is_file()


def test_finalize_refuses_an_existing_target_file(con, config, data_root):
    draft = _beta_draft(con, config)
    target = data_root / BETA_PDF
    target.parent.mkdir(parents=True)
    target.write_bytes(b"an old file")
    before = _snapshot(data_root)

    with pytest.raises(InvoiceError, match="already exists; void the old invoice or choose"):
        invoicing.finalize(data_root, config, draft)

    assert _snapshot(data_root) == before


@pytest.mark.parametrize("fail_at", ["invoices.csv", "2026.csv"])
def test_failed_write_deletes_the_pdf_and_restores_the_files(con, config, data_root, fail_at):
    draft = _beta_draft(con, config)
    before = _snapshot(data_root)
    written = []

    def writer(path, header, rows):
        written.append(path.name)
        if path.name == fail_at:
            # A write that fails after it changed the file is the worst condition.
            store.atomic_write_csv(path, header, rows)
            raise OSError("simulated failure")
        store.atomic_write_csv(path, header, rows)

    with pytest.raises(OSError, match="simulated failure"):
        invoicing.finalize(data_root, config, draft, writer=writer)

    assert written[-1] == fail_at
    assert not (data_root / BETA_PDF).exists()
    after = _snapshot(data_root)
    assert after == before
    assert _stamps(data_root) == dict.fromkeys(BETA_ENTRIES, "")
    # A new try without the failure is successful.
    invoicing.finalize(data_root, config, draft)
    assert (data_root / BETA_PDF).is_file()


def test_finalize_refuses_a_draft_that_is_not_current(con, config, data_root):
    first = _beta_draft(con, config)
    second = _beta_draft(con, config, invoice_date=date(2026, 11, 26))
    invoicing.finalize(data_root, config, first)
    before = _snapshot(data_root)

    with pytest.raises(InvoiceError, match="number 3 already exists"):
        invoicing.finalize(data_root, config, second)
    assert _snapshot(data_root) == before


def test_finalize_refuses_an_entry_that_was_billed_after_the_draft(con, config, data_root):
    draft = _beta_draft(con, config)
    rows = _time_rows(data_root)
    rows[-1]["invoice_id"] = "p3x8km5d"
    year_file = data_root / "Invoicing" / "time" / "2026.csv"
    store.atomic_write_csv(year_file, settings.TIME_HEADER, rows)
    before = _snapshot(data_root)

    with pytest.raises(InvoiceError, match="c5d6e7f8"):
        invoicing.finalize(data_root, config, draft)
    assert _snapshot(data_root) == before


def test_void_clears_the_stamps_and_renames_the_pdf(con, config, data_root):
    draft = _beta_draft(con, config)
    invoicing.finalize(data_root, config, draft)

    voided = invoicing.void(data_root, draft.invoice_id)

    folder = data_root / "Beta Agency" / "2026"
    assert [path.name for path in folder.iterdir()] == ["2026-11-25 - BETA Invoice - VOID.pdf"]
    row = _invoice_rows(data_root)[-1]
    assert row["status"] == "void"
    assert row["pdf_path"] == "Beta Agency/2026/2026-11-25 - BETA Invoice - VOID.pdf"
    assert voided.status == "void"
    assert _stamps(data_root) == dict.fromkeys(BETA_ENTRIES, "")
    assert _time_rows(data_root) == _time_rows(conftest_sample())

    # The entries can be billed again. The number of the void invoice is not used again.
    again = _beta_draft(con, config)
    assert again.entry_ids == BETA_ENTRIES
    assert again.number == 4
    invoicing.finalize(data_root, config, again)
    assert (data_root / BETA_PDF).is_file()
    assert _stamps(data_root) == dict.fromkeys(BETA_ENTRIES, again.invoice_id)

    with pytest.raises(InvoiceError, match="void already"):
        invoicing.void(data_root, draft.invoice_id)
    # A second void on the same date does not replace the first void PDF.
    invoicing.void(data_root, again.invoice_id)
    assert sorted(path.name for path in folder.iterdir()) == [
        "2026-11-25 - BETA Invoice - VOID 2.pdf",
        "2026-11-25 - BETA Invoice - VOID.pdf",
    ]


def test_void_of_an_invoice_without_a_pdf_file(data_root):
    invoicing.void(data_root, "n7w4hq2c")
    row = _invoice_rows(data_root)[0]
    assert row["status"] == "void"
    assert row["pdf_path"] == "Beta Agency/2026/2026-08-22 - BETA Invoice.pdf"
    assert _stamps(data_root, ("j2k3m4n5", "p6q7r8s9", "t2u3v4w5")) == {
        "j2k3m4n5": "",
        "p6q7r8s9": "",
        "t2u3v4w5": "p3x8km5d",
    }
    with pytest.raises(InvoiceError, match="no invoice with the id 'zzzzzzzz'"):
        invoicing.void(data_root, "zzzzzzzz")


def test_failed_void_restores_the_files_and_the_pdf_name(con, config, data_root):
    draft = _beta_draft(con, config)
    invoicing.finalize(data_root, config, draft)
    before = _snapshot(data_root)

    def writer(path, header, rows):
        store.atomic_write_csv(path, header, rows)
        if path.name == "2026.csv":
            raise OSError("simulated failure")

    with pytest.raises(OSError, match="simulated failure"):
        invoicing.void(data_root, draft.invoice_id, writer=writer)
    assert _snapshot(data_root) == before


def test_preview_changes_no_data_and_writes_to_the_temporary_folder(
    con, config, data_root, tmp_path_factory, monkeypatch
):
    import tempfile

    from test_pdf import read_back, rotated_text

    temporary = tmp_path_factory.mktemp("temporary")
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    draft = _beta_draft(con, config)
    before = _snapshot(data_root)
    opened = []

    path = invoicing.preview(draft, config, opener=opened.append)

    assert path == temporary / "dullroar_invoicing" / "2026-11-25 - BETA Invoice.pdf"
    assert path.is_file()
    assert opened == [str(path)]
    assert rotated_text(path) == ["DRAFT"]
    assert "INVOICE NUMBER 3" in read_back(path)[1]
    assert _snapshot(data_root) == before
    assert not (data_root / "Beta Agency").exists()

    # A second preview replaces the file. `open_file=False` starts no viewer.
    assert invoicing.preview(draft, config, open_file=False, opener=opened.append) == path
    assert len(opened) == 1


def test_mark_sent_and_mark_paid(data_root):
    paid = invoicing.mark_paid(data_root, "p3x8km5d", date(2026, 9, 18))
    assert paid.paid_date == date(2026, 9, 18)
    sent = invoicing.mark_sent(data_root, "p3x8km5d", date(2026, 9, 6))
    assert (sent.sent_date, sent.paid_date) == (date(2026, 9, 6), date(2026, 9, 18))
    first, second = _invoice_rows(data_root)
    assert first == _invoice_rows(conftest_sample())[0]
    assert (second["sent_date"], second["paid_date"]) == ("2026-09-06", "2026-09-18")

    invoicing.void(data_root, "p3x8km5d")
    with pytest.raises(InvoiceError, match="is void"):
        invoicing.mark_paid(data_root, "p3x8km5d", date(2026, 9, 19))
    with pytest.raises(InvoiceError, match="no invoice"):
        invoicing.mark_sent(data_root, "zzzzzzzz", date(2026, 9, 19))


def test_list_invoices(data_root):
    assert [invoice.invoice_id for invoice in invoicing.list_invoices(data_root)] == [
        "n7w4hq2c",
        "p3x8km5d",
    ]
    unpaid = invoicing.list_invoices(data_root, unpaid=True)
    assert [invoice.invoice_id for invoice in unpaid] == ["p3x8km5d"]
    assert unpaid[0].amount == Decimal("1080.00")
    assert invoicing.list_invoices(data_root, "acme") == []
    invoicing.void(data_root, "p3x8km5d")
    assert invoicing.list_invoices(data_root, "beta", unpaid=True) == []


def test_find_invoice_by_id_and_by_number(con, config, data_root):
    assert invoicing.find_invoice(data_root, "p3x8km5d").number == 2
    assert invoicing.find_invoice(data_root, "2").invoice_id == "p3x8km5d"
    assert invoicing.find_invoice(data_root, " 1 ", "beta").invoice_id == "n7w4hq2c"
    with pytest.raises(InvoiceError, match="no invoice with the number 9"):
        invoicing.find_invoice(data_root, "9")
    with pytest.raises(InvoiceError, match="no invoice with the id 'zzzzzzzz'"):
        invoicing.find_invoice(data_root, "zzzzzzzz")
    with pytest.raises(InvoiceError, match="for the client 'acme'"):
        invoicing.find_invoice(data_root, "1", "acme")

    # Two clients have the number 1 now.
    acme = invoicing.build_draft(
        con, config, "acme", date(2026, 6, 1), date(2026, 6, 30), date(2026, 7, 1)
    )
    invoicing.finalize(data_root, config, acme)
    with pytest.raises(InvoiceError, match="Give --client or the invoice id"):
        invoicing.find_invoice(data_root, "1")
    assert invoicing.find_invoice(data_root, "1", "acme").invoice_id == acme.invoice_id
    assert invoicing.find_invoice(data_root, acme.invoice_id).client == "acme"

    # A void invoice keeps its number. The invoice that is not void is preferred.
    invoicing.void(data_root, acme.invoice_id)
    assert invoicing.find_invoice(data_root, "1").invoice_id == "n7w4hq2c"
    assert invoicing.find_invoice(data_root, "1", "acme").status == "void"


def test_build_changes_no_file(con, config, data_root):
    folder = data_root / "Invoicing"
    before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    invoicing.build_draft(
        con, config, "beta", date(2026, 11, 15), date(2026, 11, 25), date(2026, 11, 25)
    )
    after = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    assert after == before
