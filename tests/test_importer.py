"""Tests of the PDF importer. The PDFs come from the renderer of the app. All data is fake."""

import dataclasses
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from dullroar_invoicing import importer, pdf, store, timeentries
from dullroar_invoicing.cli import main
from dullroar_invoicing.config import load_config
from dullroar_invoicing.importer import Page
from dullroar_invoicing.settings import INVOICES_HEADER, RATES_HEADER, TIME_HEADER
from test_pdf import make_invoice, make_lines

TODAY = date(2026, 12, 1)
ACME_FOLDER = "Acme Example"
OTHER_FOLDER = "Unknown client"
ACME_NAME = "2026-10 - ACME Invoice.pdf"
BETA_NAME = "2026-10-16 - BETA Invoice.pdf"

LONG_TEXT = (
    "A long description that must wrap to a second line in the table "
    "because it has many more words than one line of the cell can hold"
)
# The second line has the singular label `Analysis:`. The import makes it `Analyses:`.
ACME_SPECS = [
    (date(2026, 10, 1), "0.50", "Meetings: Data team."),
    (date(2026, 10, 7), "3.00", "Meetings: Planning. Analysis: Table checks."),
    (date(2026, 10, 12), "2.50", f"Analyses: {LONG_TEXT}."),
    (date(2026, 10, 20), "10", "Discussions: Design review."),
]
ACME_ENTRIES = [
    ("2026-10-01", Decimal("0.5"), "Meetings: Data team."),
    ("2026-10-07", Decimal("3"), "Meetings: Planning. Analyses: Table checks."),
    ("2026-10-12", Decimal("2.5"), f"Analyses: {LONG_TEXT}."),
    ("2026-10-20", Decimal("10"), "Discussions: Design review."),
]
BETA_SPECS = [
    (date(2026, 10, 5), "2", "Analyses: Ticket 2001."),
    (date(2026, 10, 6), "3", f"Meetings: Data strategy. Analysis: {LONG_TEXT}."),
    (date(2026, 10, 7), "8.5", "Discussions: Load plan."),
    (date(2026, 10, 8), "7.50", "Analyses: Load tests."),
]
BETA_ENTRIES = [
    ("2026-10-05", Decimal("2"), "Analyses: Ticket 2001."),
    ("2026-10-06", Decimal("3"), f"Meetings: Data strategy. Analyses: {LONG_TEXT}."),
    ("2026-10-07", Decimal("8.5"), "Discussions: Load plan."),
    ("2026-10-08", Decimal("7.5"), "Analyses: Load tests."),
]


def render(data_root, client_key, name, lines, number, invoice_date, folder=None):
    """Draw an invoice PDF in the folder of the client. Return its path relative to the root."""
    config = load_config(data_root / "Invoicing" / "config.yaml")
    client = config.clients[client_key]
    invoice = make_invoice(client, lines, number, invoice_date)
    relative = f"{folder or client.pdf_folder}/{invoice_date.year}/{name}"
    pdf.render(invoice, client, config.me, data_root / relative, lines=lines)
    return relative


def render_acme(data_root, name=ACME_NAME, number=12, rate="190.00", specs=ACME_SPECS):
    return render(data_root, "acme", name, make_lines(specs, rate), number, date(2026, 11, 2))


def render_beta(
    data_root, name=BETA_NAME, number=5, invoice_date=date(2026, 10, 16), specs=BETA_SPECS
):
    return render(data_root, "beta", name, make_lines(specs, "180.00"), number, invoice_date)


def invoice_rows(data_root):
    return store.read_rows(data_root / "Invoicing" / "invoices.csv", INVOICES_HEADER)


def entries_of(data_root, invoice_id, year=2026):
    rows = store.read_rows(data_root / "Invoicing" / "time" / f"{year}.csv", TIME_HEADER)
    return [
        (row["date"], Decimal(row["hours"]), row["description"])
        for row in rows
        if row["invoice_id"] == invoice_id
    ]


def snapshot(data_root):
    """Return the content of each file in the data root."""
    return {
        path.relative_to(data_root).as_posix(): path.read_bytes()
        for path in sorted(data_root.rglob("*"))
        if path.is_file()
    }


def run(data_root, **options):
    return importer.import_pdfs(data_root, today=TODAY, **options)


# --- File names ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("2026-10 - ACME Invoice.pdf", (2026, 10, None, "ACME")),
        ("2025-06 ACME Billing.pdf", (2025, 6, None, "ACME")),
        ("2026-11-25 - BETA Invoice.pdf", (2026, 11, 25, "BETA")),
        ("2026-11-25 - BETA Invoice for Beta Example.pdf", (2026, 11, 25, "BETA")),
        ("2025-06-30 ACME Invoice.pdf", (2025, 6, 30, "ACME")),  # the 2025 record
        (
            "2026-12-01 - Gamma Example Invoice.PDF",
            (2026, 12, 1, "Gamma Example"),
        ),  # a name of the app
    ],
)
def test_classify_name_accepts_each_invoice_pattern(name, expected):
    found = importer.classify_name(name)
    assert found is not None
    assert (found.year, found.month, found.day, found.label) == expected


@pytest.mark.parametrize(
    "name",
    [
        "Gamma Example Travel Notes.pdf",
        "Contract 2026.pdf",
        "2026-12-01 - ACME Invoice - VOID.pdf",
        "2026-13 - ACME Invoice.pdf",
        "2026-02-30 - BETA Invoice.pdf",
        "2026-10 - ACME Invoice.docx",
    ],
)
def test_classify_name_refuses_a_name_that_is_not_an_invoice(name):
    assert importer.classify_name(name) is None


def test_name_without_a_day_gives_the_last_day_of_the_month():
    assert importer.classify_name("2025-06 ACME Billing.pdf").fallback_date() == date(2025, 6, 30)
    assert importer.classify_name("2025-06-12 ACME Invoice.pdf").fallback_date() == date(
        2025, 6, 12
    )


# --- Round trips ----------------------------------------------------------------


def test_direct_round_trip(data_root):
    relative = render_acme(data_root)

    result = run(data_root)

    assert result.needs_review == {}
    assert result.not_recognized == {}
    (row,) = result.invoices
    assert invoice_rows(data_root)[-1] == row
    invoice_id = row.pop("invoice_id")
    assert row == {
        "client": "acme",
        "number": "12",
        "invoice_date": "2026-11-02",
        "period_start": "2026-10-01",
        "period_end": "2026-10-20",
        "hours": "16.0",
        "rate": "190.00",
        "amount": "3040.00",
        "pdf_path": relative,
        "sent_date": "2026-11-02",
        "paid_date": "",
        "status": "final",
        "source": "import",
    }
    assert entries_of(data_root, invoice_id) == ACME_ENTRIES


def test_agency_round_trip(data_root):
    relative = render_beta(data_root)

    result = run(data_root)

    assert result.needs_review == {}
    (row,) = result.invoices
    assert row["client"] == "beta"
    assert row["number"] == "5"
    assert row["invoice_date"] == "2026-10-16"
    assert (row["period_start"], row["period_end"]) == ("2026-10-05", "2026-10-08")
    assert (row["hours"], row["rate"], row["amount"]) == ("21.0", "180.00", "3780.00")
    assert row["pdf_path"] == relative
    assert entries_of(data_root, row["invoice_id"]) == BETA_ENTRIES
    assert result.notes == []  # The dates are in one pay period.


def test_2025_layout_has_no_number_and_makes_the_year_file(data_root):
    specs = [
        (date(2025, 6, 3), "1", "Meetings: Kickoff. Analysis: First tables."),
        (date(2025, 6, 17), "0.5", "Discussions: Plan."),
    ]
    lines = make_lines(specs, "170.00")
    render(data_root, "acme", "2025-06-30 ACME Invoice.pdf", lines, None, date(2025, 6, 30))

    result = run(data_root)

    assert result.needs_review == {}
    (row,) = result.invoices
    assert row["number"] == ""
    assert row["invoice_date"] == "2025-06-30"
    assert row["amount"] == "255.00"
    assert entries_of(data_root, row["invoice_id"], year=2025) == [
        ("2025-06-03", Decimal("1"), "Meetings: Kickoff. Analyses: First tables."),
        ("2025-06-17", Decimal("0.5"), "Discussions: Plan."),
    ]


def test_analysis_becomes_analyses(data_root):
    render_acme(data_root)
    (row,) = run(data_root).invoices
    descriptions = [entry[2] for entry in entries_of(data_root, row["invoice_id"])]
    assert "Meetings: Planning. Analyses: Table checks." in descriptions
    assert not any("Analysis:" in text for text in descriptions)


@pytest.mark.parametrize("layout", ["direct", "agency"])
def test_fallback_reads_the_words_when_no_table_is_found(data_root, monkeypatch, layout):
    if layout == "direct":
        render_acme(data_root)
        expected = ACME_ENTRIES
    else:
        render_beta(data_root)
        expected = BETA_ENTRIES
    monkeypatch.setattr(importer, "_extract_tables", lambda page: [])

    result = run(data_root)

    assert result.needs_review == {}
    (row,) = result.invoices
    assert entries_of(data_root, row["invoice_id"]) == expected


def test_many_pages_round_trip(data_root):
    specs = [
        (date(2026, 10, 1 + index % 28), "1", f"Analyses: Ticket {index}.") for index in range(28)
    ]
    specs = [(day, hours, f"{text[:-1]} {LONG_TEXT}.") for day, hours, text in specs]
    render_acme(data_root, specs=specs)

    result = run(data_root)

    assert result.needs_review == {}
    (row,) = result.invoices
    assert (row["hours"], row["amount"]) == ("28.0", "5320.00")
    assert len(entries_of(data_root, row["invoice_id"])) == 28


# --- Parse without a PDF --------------------------------------------------------

DIRECT_TABLE = (
    ("Date", "Description", "Hours", "Amounts"),
    ("6/3/2025", "Meetings: Kickoff.", "1", "$170.00"),
    ("", "", "", ""),
    ("", "Total", "1", "$170.00"),
)


def test_direct_pdf_without_a_date_line_uses_the_file_name_and_reports_it():
    name = importer.classify_name("2025-06 ACME Billing.pdf")
    parsed = importer.parse_pages([Page(tables=(DIRECT_TABLE,), text="Payable To:")], name)
    assert parsed.failures == []
    assert parsed.invoice_date == date(2025, 6, 30)
    assert parsed.number is None
    assert "file name" in parsed.notes[0]


def test_header_match_ignores_case_and_line_breaks():
    table = (
        ("hours", "Description", "Unit\nPrice", "AMOUNT"),
        ("2", "11/16/2026 - Analyses: Ticket.", "$180.00", "$360.00"),
        ("", "PAY THIS AMOUNT", "", "$360.00"),
    )
    name = importer.classify_name("2026-11-25 - BETA Invoice.pdf")
    text = "INVOICE NUMBER 8\nINVOICE DATE 11/25/2026"
    parsed = importer.parse_pages([Page(tables=(table,), text=text)], name)
    assert parsed.failures == []
    assert (parsed.layout, parsed.number, parsed.invoice_date) == ("agency", 8, date(2026, 11, 25))


def test_pdf_without_a_known_table_is_a_failure():
    name = importer.classify_name("2026-10 - ACME Invoice.pdf")
    table = (("Item", "Cost"), ("Travel", "$20.00"))
    parsed = importer.parse_pages([Page(tables=(table,), text="Date: 1/1/2026")], name)
    assert parsed.lines == []
    assert "No line-item table" in parsed.failures[0]


# --- Needs review ---------------------------------------------------------------


def test_bad_line_amount_needs_review_and_accept_warnings_imports_it(data_root, capsys):
    lines = make_lines(BETA_SPECS, "180.00")
    lines[0] = dataclasses.replace(lines[0], amount=Decimal("380.00"))  # 2 x 180.00 is 360.00
    relative = render(data_root, "beta", BETA_NAME, lines, 5, date(2026, 10, 16))
    before = snapshot(data_root)

    assert main(["import", "pdfs"], today=TODAY) == 0

    out = capsys.readouterr().out
    assert "## Needs review" in out
    assert f"`{relative}`: not imported." in out
    assert "2 hours x $180.00 is not $380.00" in out
    after = snapshot(data_root)
    after.pop("Invoicing/import-report.md")
    assert after == before

    assert main(["import", "pdfs", "--accept-warnings"], today=TODAY) == 0

    assert "the warnings were accepted" in capsys.readouterr().out
    row = invoice_rows(data_root)[-1]
    assert (row["pdf_path"], row["amount"]) == (relative, "3800.00")
    assert len(entries_of(data_root, row["invoice_id"])) == 4


def test_total_that_is_not_the_sum_needs_review(data_root, monkeypatch):
    real = pdf._totals
    with monkeypatch.context() as patch:
        patch.setattr(pdf, "_totals", lambda lines: (real(lines)[0], real(lines)[1] + 2))
        relative = render_acme(data_root)
    rows_before = invoice_rows(data_root)

    result = run(data_root)

    assert list(result.needs_review) == [relative]
    assert "is not the total $3,042.00" in result.needs_review[relative][0]
    assert result.invoices == []
    assert invoice_rows(data_root) == rows_before

    result = run(data_root, accept_warnings=True)

    assert list(result.accepted) == [relative]
    (row,) = result.invoices
    assert row["amount"] == "3042.00"  # the total as printed


# --- Idempotent, dry run, report -------------------------------------------------


def test_second_run_adds_nothing(data_root):
    acme = render_acme(data_root)
    beta = render_beta(data_root)
    first = run(data_root, seed_rates=True)
    assert len(first.invoices) == 2
    assert len(first.entries) == 8
    before = snapshot(data_root)

    second = run(data_root, seed_rates=True)

    assert second.invoices == []
    assert second.entries == []
    assert second.rates == []
    assert second.already == [acme, beta]
    after = snapshot(data_root)
    del before["Invoicing/import-report.md"], after["Invoicing/import-report.md"]
    assert after == before


def test_line_that_is_an_unbilled_entry_already_gets_the_invoice_and_no_copy(data_root):
    entry = timeentries.add_entry(
        data_root, "acme", date(2026, 10, 1), Decimal("0.5"), "Meeting: Data team"
    )
    render_acme(data_root)

    result = run(data_root)

    (row,) = result.invoices
    assert len(result.entries) == 3
    assert timeentries.get_entry(data_root, entry.id).invoice_id == row["invoice_id"]
    assert entries_of(data_root, row["invoice_id"]) == ACME_ENTRIES


def test_dry_run_changes_no_file(data_root, capsys):
    relative = render_acme(data_root)
    render_beta(data_root)
    before = snapshot(data_root)

    assert main(["import", "pdfs", "--dry-run", "--seed-rates"], today=TODAY) == 0

    out = capsys.readouterr().out
    assert "## Would import" in out
    assert relative in out
    assert snapshot(data_root) == before


def test_import_report_prints_the_last_report(data_root, capsys):
    assert main(["import", "report"]) == 1
    assert "There is no import report" in capsys.readouterr().err

    render_acme(data_root)
    assert main(["import", "pdfs"], today=TODAY) == 0
    first = capsys.readouterr().out
    report = (data_root / "Invoicing" / importer.REPORT_FILE).read_text(encoding="utf-8")
    assert first.startswith(report)
    assert "Date: 2026-12-01. Mode: import." in report

    assert main(["import", "report"]) == 0
    assert capsys.readouterr().out == report


def test_import_needs_a_data_root(capsys):
    assert main(["import", "pdfs"]) == 2
    assert "inv init" in capsys.readouterr().err


def test_import_bad_input_is_a_one_line_error(data_root, capsys):
    assert main(["import", "pdfs", "--client", "nobody"]) == 1
    assert "Unknown client 'nobody'" in capsys.readouterr().err
    assert main(["import", "pdfs", str(data_root / "no-such-folder")]) == 1
    assert "does not exist" in capsys.readouterr().err
    assert main(["import", "pdfs", "--no-such-option"]) == 2


# --- Files and clients ------------------------------------------------------------


def test_files_that_are_not_invoices_are_listed_and_not_imported(data_root, tmp_path_factory):
    folder = data_root / ACME_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Contract 2026.pdf").write_bytes(b"not a real PDF")
    (folder / "2026-09 - ACME Invoice.pdf").write_bytes(b"not a real PDF")
    outside = tmp_path_factory.mktemp("outside") / ACME_NAME
    outside.write_bytes(b"not a real PDF")
    lines = make_lines(ACME_SPECS, "190.00")
    other = render(data_root, "acme", ACME_NAME, lines, 12, date(2026, 11, 2), folder=OTHER_FOLDER)

    result = run(data_root, paths=[data_root, outside])

    assert result.invoices == []
    assert "not an invoice name" in result.not_recognized[f"{ACME_FOLDER}/Contract 2026.pdf"]
    assert "not in the data root" in result.not_recognized[str(outside)]
    assert "Use --client" in result.not_recognized[other]
    assert list(result.needs_review) == [f"{ACME_FOLDER}/2026-09 - ACME Invoice.pdf"]


def test_client_option_gives_the_client_of_a_file_in_another_folder(data_root):
    lines = make_lines(ACME_SPECS, "190.00")
    other = render(data_root, "acme", ACME_NAME, lines, 12, date(2026, 11, 2), folder=OTHER_FOLDER)

    result = run(data_root, paths=[data_root / other], client="acme")

    (row,) = result.invoices
    assert (row["client"], row["pdf_path"]) == ("acme", other)


def test_dates_in_two_months_only_warn(data_root):
    specs = [*ACME_SPECS, (date(2026, 11, 2), "1", "Meetings: Late.")]
    relative = render_acme(data_root, specs=specs)

    result = run(data_root)

    assert len(result.invoices) == 1
    assert any(relative in note and "not in one month" in note for note in result.notes)


# --- Numbering and rates ----------------------------------------------------------


def test_numbering_report_flags_a_duplicate_and_a_gap_and_changes_no_number(data_root):
    # The sample data has the numbers 1 and 2 for `beta`.
    old_rows = invoice_rows(data_root)
    render_beta(data_root, name="2026-10-02 - BETA Invoice.pdf", number=2)
    late = [(date(2026, 10, 19), "4", "Analyses: Ticket 2002.")]
    late_name = "2026-10-30 - BETA Invoice.pdf"
    render_beta(data_root, late_name, number=5, invoice_date=date(2026, 10, 30), specs=late)

    result = run(data_root)

    (found,) = result.numbering
    assert found.client == "beta"
    assert found.numbers == (1, 2, 2, 5)
    assert found.duplicates == (2,)
    assert found.gaps == (3, 4)
    assert found.next_number == 6
    assert "Duplicate: the number 2" in result.report
    assert "Gap: the number 3" in result.report
    rows = invoice_rows(data_root)
    assert rows[: len(old_rows)] == old_rows
    assert [row["number"] for row in rows] == ["1", "2", "2", "5"]


def test_numbering_report_does_not_count_void_invoices_or_empty_numbers():
    rows = [
        {"client": "acme", "number": "", "invoice_date": "2025-06-30", "status": "final"},
        {"client": "acme", "number": "3", "invoice_date": "2026-01-31", "status": "void"},
        {"client": "acme", "number": "4", "invoice_date": "2026-02-28", "status": "final"},
    ]
    (found,) = importer.numbering_report(rows)
    assert (found.numbers, found.duplicates, found.gaps) == ((4,), (), ())
    assert importer.numbering_report(rows[:2]) == []


def test_rate_change_points():
    observed = [
        (date(2025, 6, 3), Decimal("170.00")),
        (date(2025, 7, 9), Decimal("170.00")),
        (date(2026, 7, 2), Decimal("190.00")),
        (date(2026, 9, 1), Decimal("190.00")),
        (date(2026, 9, 15), Decimal("200.00")),
    ]
    assert importer.rate_change_points(observed) == [
        (date(2025, 6, 1), Decimal("170.00")),
        (date(2026, 7, 1), Decimal("190.00")),
        (date(2026, 9, 15), Decimal("200.00")),  # the rate changes in the month
    ]


def test_seed_rates_adds_change_points_and_never_overwrites_a_row(data_root):
    rates_file = data_root / "Invoicing" / "rates.csv"
    old_rows = store.read_rows(rates_file, RATES_HEADER)
    # The sample data has `acme,2025-06-01,170.00`. This PDF shows 160.00 for that month.
    early = make_lines([(date(2025, 6, 3), "1", "Meetings: Kickoff.")], "160.00")
    render(data_root, "acme", "2025-06 ACME Billing.pdf", early, None, date(2025, 6, 30))
    render_acme(data_root, rate="220.00")

    result = run(data_root)

    assert result.rates == []
    assert store.read_rows(rates_file, RATES_HEADER) == old_rows
    assert "Use --seed-rates" in result.report

    result = run(data_root, seed_rates=True)

    new_row = {"client": "acme", "effective_from": "2026-10-01", "hourly_rate": "220.00"}
    assert result.rates == [new_row]
    assert store.read_rows(rates_file, RATES_HEADER) == [*old_rows, new_row]
    assert "rates.csv has 170.00 from that date. The row was not changed." in result.report

    assert run(data_root, seed_rates=True).rates == []
    assert store.read_rows(rates_file, RATES_HEADER) == [*old_rows, new_row]


# --- BETA folder move --------------------------------------------------------------

BETA_FOLDER = "Beta Agency"
BETA_INVOICES = [
    "2025-12-19 - BETA Invoice.pdf",
    "2026-08-07 - BETA Invoice.pdf",
    "2026-11-25 - BETA Invoice for Beta Example.pdf",
]
# A letter, a W-9, a schedule and a file that is not a PDF.
BETA_OTHERS = [
    "Letter of engagement.pdf",
    "W-9.pdf",
    "2026 BETA pay schedule.pdf",
    "2026-08-07 - BETA Invoice notes.txt",
]
BETA_IN_YEAR = "2026/2026-09-05 - BETA Invoice.pdf"


def agency_source(name):
    return f"{BETA_FOLDER}/{name}"


def agency_target(name):
    return f"{BETA_FOLDER}/{name[:4]}/{name}"


def make_agency_client(data_root):
    """Put invoice PDFs and other files in the BETA folder. Add rows for two of the invoices."""
    folder = data_root / BETA_FOLDER
    (folder / "2026").mkdir(parents=True)
    for name in [*BETA_INVOICES, *BETA_OTHERS, BETA_IN_YEAR]:
        (folder / name).write_bytes(name.encode())
    rows = invoice_rows(data_root)
    template = rows[0]
    for index, name in enumerate(BETA_INVOICES[:2]):
        changes = {
            "invoice_id": f"agencymove{index}",
            "number": "",
            "pdf_path": agency_source(name),
        }
        rows.append({**template, **changes})
    store.atomic_write_csv(data_root / "Invoicing" / "invoices.csv", INVOICES_HEADER, rows)


def pdf_paths(data_root):
    return {row["invoice_id"]: row["pdf_path"] for row in invoice_rows(data_root)}


def test_move_agency_dry_run_lists_the_moves_and_changes_nothing(data_root, capsys):
    make_agency_client(data_root)
    before = snapshot(data_root)

    assert main(["import", "move-agency", "--dry-run"]) == 0

    out = capsys.readouterr().out
    for name in BETA_INVOICES:
        assert f"Would move  {agency_source(name)} -> {agency_target(name)}" in out
    for name in [*BETA_OTHERS, BETA_IN_YEAR]:
        assert agency_source(name) not in out
    assert snapshot(data_root) == before
    assert importer.plan_move_agency(data_root) == [
        importer.Move(source=agency_source(name), target=agency_target(name))
        for name in BETA_INVOICES
    ]
    assert snapshot(data_root) == before


def test_move_agency_uses_the_configured_folder_and_literal_file_label(data_root):
    config = load_config(data_root / "Invoicing" / "config.yaml")
    client = dataclasses.replace(
        config.clients["beta"], pdf_folder="Custom Agency", file_label="AG[1]+"
    )
    config = dataclasses.replace(config, clients={"custom": client})
    folder = data_root / "Custom Agency"
    folder.mkdir()
    name = "2026-04-02 - AG[1]+ Invoice.pdf"
    (folder / name).write_bytes(b"synthetic invoice")
    (folder / "2026-04-02 - AG1 Invoice.pdf").write_bytes(b"unrelated file")

    assert importer.plan_move_agency(data_root, config) == [
        importer.Move(source=f"Custom Agency/{name}", target=f"Custom Agency/2026/{name}")
    ]


@pytest.mark.parametrize("count", [0, 2])
def test_move_agency_refuses_missing_or_ambiguous_agency_clients(data_root, count):
    config = load_config(data_root / "Invoicing" / "config.yaml")
    client = config.clients["beta"]
    config = dataclasses.replace(config, clients={str(i): client for i in range(count)})
    before = snapshot(data_root)

    with pytest.raises(importer.ImporterError, match="exactly one client"):
        importer.move_agency(data_root, config)

    assert snapshot(data_root) == before


def test_move_agency_moves_only_the_invoice_pdfs(data_root, capsys):
    make_agency_client(data_root)
    folder = data_root / BETA_FOLDER

    assert main(["import", "move-agency", "--yes"]) == 0

    out = capsys.readouterr().out
    for name in BETA_INVOICES:
        assert f"Moved  {agency_source(name)} -> {agency_target(name)}" in out
        assert not (folder / name).exists()
        assert (data_root / agency_target(name)).read_bytes() == name.encode()
    for name in [*BETA_OTHERS, BETA_IN_YEAR]:
        assert agency_source(name) not in out
        assert (folder / name).read_bytes() == name.encode()


def test_move_agency_updates_pdf_path_and_a_second_run_moves_nothing(data_root, capsys):
    make_agency_client(data_root)
    expected = pdf_paths(data_root)
    expected["agencymove0"] = agency_target(BETA_INVOICES[0])
    expected["agencymove1"] = agency_target(BETA_INVOICES[1])

    moves = importer.move_agency(data_root)

    assert [move.source for move in moves] == [agency_source(name) for name in BETA_INVOICES]
    assert pdf_paths(data_root) == expected
    after = snapshot(data_root)

    assert importer.plan_move_agency(data_root) == []
    assert importer.move_agency(data_root) == []
    assert main(["import", "move-agency", "--yes"]) == 0
    assert "There is no file to move." in capsys.readouterr().out
    assert snapshot(data_root) == after


def test_move_agency_without_yes_and_without_dry_run_is_refused(data_root, capsys):
    make_agency_client(data_root)
    before = snapshot(data_root)

    assert main(["import", "move-agency"]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--yes" in captured.err
    assert len(captured.err.splitlines()) == 1
    assert snapshot(data_root) == before


def test_move_agency_does_not_replace_a_file_that_is_at_the_target(data_root, capsys):
    make_agency_client(data_root)
    name = BETA_INVOICES[1]
    (data_root / agency_target(name)).write_bytes(b"a different file")
    before = pdf_paths(data_root)

    assert main(["import", "move-agency", "--yes"]) == 0

    assert f"Not moved  {agency_source(name)}" in capsys.readouterr().out
    assert (data_root / agency_source(name)).read_bytes() == name.encode()
    assert (data_root / agency_target(name)).read_bytes() == b"a different file"
    paths = pdf_paths(data_root)
    assert paths["agencymove1"] == before["agencymove1"]
    assert paths["agencymove0"] == agency_target(BETA_INVOICES[0])


def test_move_agency_puts_the_files_back_when_the_write_fails(data_root, monkeypatch):
    make_agency_client(data_root)
    before = snapshot(data_root)
    real_write = store.atomic_write_csv
    calls = []

    def failing_write(path, header, rows, **options):
        calls.append(path)
        if len(calls) == 1:
            raise OSError("The disk is full.")
        real_write(path, header, rows, **options)

    monkeypatch.setattr(store, "atomic_write_csv", failing_write)

    with pytest.raises(OSError, match="The disk is full"):
        importer.move_agency(data_root)

    assert snapshot(data_root) == before


def test_move_agency_needs_a_data_root(capsys):
    assert main(["import", "move-agency", "--no-such-option"]) == 2
    capsys.readouterr()
    assert main(["import", "move-agency", "--dry-run"]) == 2
    assert "inv init" in capsys.readouterr().err


# --- Sheets import (spec 10.5) ---------------------------------------------------

# The sample data has two imported `beta` invoices. The last one ends on 2026-09-05.
SHEET = Path(__file__).resolve().parent / "fixtures" / "sheets-beta.csv"
SHEET_ENTRIES = [
    ("2026-09-14", "2.5", "Meetings: Sample planning. Analyses: Sample ticket 2001."),
    ("2026-09-29", "1.0", "Discussions: Sample model."),
    ("2026-09-20", "1.5", "Analyses: Sample columns E, F."),
]


def time_rows(data_root, year=2026):
    return store.read_rows(data_root / "Invoicing" / "time" / f"{year}.csv", TIME_HEADER)


def run_sheets(data_root, sheet=SHEET, client="beta", **options):
    return importer.import_sheets(data_root, sheet, client=client, today=TODAY, **options)


def write_sheet(folder, *lines):
    path = folder / "export.csv"
    path.write_text("\n".join(["Date,Description,Hours,Amount,Month", *lines, ""]), "utf-8")
    return path


def test_sheets_adds_the_new_rows_once(data_root):
    before = time_rows(data_root)

    result = run_sheets(data_root)

    assert result.cutoff == date(2026, 9, 5)
    added = time_rows(data_root)[len(before) :]
    assert time_rows(data_root)[: len(before)] == before
    assert added == result.entries
    assert [(row["date"], row["hours"], row["description"]) for row in added] == SHEET_ENTRIES
    assert all(row["client"] == "beta" and row["invoice_id"] == "" for row in added)
    assert len({row["id"] for row in time_rows(data_root)}) == len(before) + 3
    # Row 9 is the entry `k4m5n6p7` of the sample data. It gets no copy.
    assert result.already == [9]
    assert "## Imported" in result.report
    assert "- Time entries: 3." in result.report

    after = time_rows(data_root)
    again = run_sheets(data_root)

    assert again.entries == []
    assert again.already == [6, 7, 8, 9]
    assert time_rows(data_root) == after


def test_sheets_normalizes_descriptions_to_plural_labels(data_root):
    result = run_sheets(data_root)

    for row in result.entries:
        assert "Meeting:" not in row["description"]
        assert "Analysis:" not in row["description"]
        assert "Discussion:" not in row["description"]
    assert result.entries[0]["description"].startswith("Meetings: ")
    assert result.entries[1]["description"].startswith("Discussions: ")


def test_sheets_reports_a_mismatch_of_hours_and_of_amount(data_root):
    result = run_sheets(data_root)

    # The rows on or before 2026-09-05 are only compared. The sheet has 3 hours
    # on 2026-08-12 and the entry from the PDF has 3.5 hours.
    assert result.checked == 4
    assert len(result.mismatches) == 1
    assert result.mismatches[0].startswith("2026-08-12: the sheet has 3 hours.")
    assert "3.5 hours" in result.mismatches[0]
    # Row 7 has $190.00 for 1 hour. The rate in `rates.csv` is 90.00.
    assert len(result.amounts) == 1
    assert result.amounts[0].startswith("Row 7 (2026-09-29): the amount $190.00 is not")
    assert "$180.00" in result.amounts[0]
    assert f"- Mismatch: {result.mismatches[0]}" in result.report
    assert f"- Mismatch: {result.amounts[0]}" in result.report
    # The amount is never stored.
    assert all("190.00" not in ",".join(row.values()) for row in time_rows(data_root))


def test_sheets_reports_an_old_date_that_has_no_entry_or_no_row(data_root, tmp_path_factory):
    sheet = write_sheet(
        tmp_path_factory.mktemp("sheets"),
        "8/11/2026,Meetings: Sample standup.,2,$360.00,2026-08",
        "8/20/2026,Meetings: Sample extra.,1,$180.00,2026-08",
        "8/25/2026,Meetings: Sample review.,4,$720.00,2026-08",
    )
    before = snapshot(data_root)

    result = run_sheets(data_root, sheet, dry_run=True)

    assert result.entries == []
    assert result.mismatches == [
        "2026-08-12: the time entries have 3.5 hours. No sheet row has this date.",
        "2026-08-20: the sheet has 1 hours. No time entry has this date.",
    ]
    assert snapshot(data_root) == before


def test_sheets_accepts_a_row_that_is_out_of_date_order(data_root):
    result = run_sheets(data_root)

    assert [row["date"] for row in result.entries] == ["2026-09-14", "2026-09-29", "2026-09-20"]
    notes = [note for note in result.notes if note.startswith("Row 8 has the date 2026-09-20")]
    assert len(notes) == 1
    assert "The row was accepted." in notes[0]


def test_sheets_client_without_an_imported_invoice_gets_all_rows(data_root, tmp_path_factory):
    sheet = write_sheet(
        tmp_path_factory.mktemp("sheets"),
        "2025-12-30,Analysis: Sample year end.,2,$360.00,2025-12",
        '1/5/2026,"Meeting: Sample start, part 1.",1.25,$225.00,2026-01',
        '1/5/2026,"Meeting: Sample start, part 1.",1.25,$225.00,2026-01',
        "1/20,Meeting: Sample row without a year.,1,$180.00,2026-01",
        ",Total,4.5,$810.00,",
    )

    result = run_sheets(data_root, sheet, client="gamma")

    assert result.cutoff is None
    assert result.checked == 0
    assert [(row["date"], row["hours"]) for row in result.entries] == [
        ("2025-12-30", "2.0"),
        ("2026-01-05", "1.25"),
    ]
    assert time_rows(data_root, 2025) == [result.entries[0]]
    assert result.entries[0]["description"] == "Analyses: Sample year end."
    assert any("Row 4" in note and "same as row 3" in note for note in result.notes)
    assert len(result.needs_review) == 1
    assert result.needs_review[0].startswith("Row 5 cannot be read: 1/20 |")
    assert result.amounts == []


def test_sheets_bad_input_is_an_error(data_root, tmp_path_factory):
    folder = tmp_path_factory.mktemp("sheets")
    no_header = folder / "other.csv"
    no_header.write_text("When,What\n1/5/2026,Sample\n", "utf-8")

    with pytest.raises(importer.ImporterError, match="Unknown client"):
        run_sheets(data_root, client="nobody")
    with pytest.raises(importer.ImporterError, match="does not exist"):
        run_sheets(data_root, folder / "absent.csv")
    with pytest.raises(importer.ImporterError, match="has no header row"):
        run_sheets(data_root, no_header)


def test_cli_import_sheets(data_root, capsys):
    before = snapshot(data_root)

    assert main(["import", "sheets", "--client", "beta", "--dry-run", str(SHEET)], today=TODAY) == 0

    out = capsys.readouterr().out
    assert "## Would import" in out
    assert "Mode: dry run (no file was changed)." in out
    assert "2026-09-14: 2.5 hours. Meetings: Sample planning." in out
    assert snapshot(data_root) == before

    assert main(["import", "sheets", "--client", "beta", str(SHEET)], today=TODAY) == 0

    out = capsys.readouterr().out
    assert "- Time entries: 3." in out
    assert len(time_rows(data_root)) == 13 + 3
    report = (data_root / "Invoicing" / importer.REPORT_FILE).read_text(encoding="utf-8")
    assert out.startswith(report)
    assert main(["import", "report"]) == 0
    assert capsys.readouterr().out == report

    assert main(["import", "sheets", "--client", "beta", str(SHEET)], today=TODAY) == 0
    assert "## Imported\n\n- None." in capsys.readouterr().out
    assert len(time_rows(data_root)) == 13 + 3


def test_cli_import_sheets_bad_arguments(data_root, capsys):
    assert main(["import", "sheets", str(SHEET)]) == 2
    assert "--client" in capsys.readouterr().err
    assert main(["import", "sheets", "--client", "nobody", str(SHEET)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("inv import sheets: Unknown client 'nobody'.")
    assert len(err.strip().splitlines()) == 1
