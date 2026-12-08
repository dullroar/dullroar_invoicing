"""Tests of the PDF renderer and of `openfile`. They use only fake data.

`read_back` and `read_pages` read a PDF with `pdfplumber`. The importer tests use them too.
"""

from datetime import date, timedelta
from decimal import Decimal

import pdfplumber
import pytest

from dullroar_invoicing import openfile, pdf
from dullroar_invoicing.config import load_config
from dullroar_invoicing.model import Invoice, InvoiceLine

DIRECT_HEADER = ["Date", "Description", "Hours", "Amounts"]
AGENCY_HEADER = ["HOURS", "DESCRIPTION", "UNIT PRICE", "AMOUNT"]


def read_pages(path):
    """Return one `(rows, text)` pair for each page of the PDF at `path`.

    `rows` is the list of table rows from `extract_tables`. Each row is a list of text
    values. An empty cell is `""`. A wrapped cell has `\\n` between its lines.
    """
    pages = []
    with pdfplumber.open(path) as document:
        for page in document.pages:
            rows = [
                [cell or "" for cell in row] for table in page.extract_tables() for row in table
            ]
            pages.append((rows, page.extract_text() or ""))
    return pages


def read_back(path):
    """Return `(rows, text)` for the full PDF at `path`: all table rows and all text."""
    pages = read_pages(path)
    rows = [row for page_rows, _ in pages for row in page_rows]
    text = "\n".join(page_text for _, page_text in pages)
    return rows, text


def one_line(cell):
    """Join the lines of a wrapped cell."""
    return cell.replace("\n", " ")


def make_lines(specs, rate):
    """Make invoice lines from `(date, hours, description)` values."""
    rate = Decimal(rate)
    return [
        InvoiceLine(
            date=day,
            hours=Decimal(hours),
            description=description,
            rate=rate,
            amount=(Decimal(hours) * rate).quantize(Decimal("0.01")),
        )
        for day, hours, description in specs
    ]


def make_invoice(client, lines, number, invoice_date):
    return Invoice(
        invoice_id="inv00001",
        client=client.key,
        number=number,
        invoice_date=invoice_date,
        period_start=min(line.date for line in lines),
        period_end=max(line.date for line in lines),
        hours=sum((line.hours for line in lines), Decimal("0")),
        rate=lines[0].rate,
        amount=sum((line.amount for line in lines), Decimal("0")),
        pdf_path="",
    )


@pytest.fixture
def config(data_root):
    return load_config(data_root / "Invoicing" / "config.yaml")


@pytest.fixture
def direct_lines():
    return make_lines(
        [
            (date(2026, 10, 1), "0.50", "Meetings: Data team."),
            (date(2026, 10, 7), "3.00", "Meetings: Planning. Analyses: Table checks."),
            (
                date(2026, 10, 12),
                "2.50",
                "Analyses: A long description that must wrap to a second line in the table "
                "because it has many more words than one line of the cell can hold.",
            ),
            (date(2026, 10, 20), "10", "Discussions: Design review."),
        ],
        "190.00",
    )


@pytest.fixture
def agency_lines():
    return make_lines(
        [
            (date(2026, 11, 16), "2", "Analyses: Ticket 1001."),
            (
                date(2026, 11, 17),
                "3",
                "Meetings: Data strategy. Analyses: Ticket 1001 and a long list of column "
                "names that must wrap to a second line in the table cell.",
            ),
            (date(2026, 11, 18), "8.5", "Discussions: Load plan."),
            (date(2026, 11, 19), "7.50", "Analyses: Load tests."),
        ],
        "180.00",
    )


def test_direct_round_trip(config, direct_lines, tmp_path):
    client = config.clients["acme"]
    invoice = make_invoice(client, direct_lines, 12, date(2026, 11, 2))
    path = tmp_path / "out" / "direct.pdf"

    result = pdf.render(invoice, client, config.me, path, lines=direct_lines)

    assert result == path
    rows, text = read_back(path)
    assert rows[0] == DIRECT_HEADER
    body = [[one_line(cell) for cell in row] for row in rows[1:-1]]
    assert body == [
        ["10/1/2026", "Meetings: Data team.", "0.5", "$95.00"],
        ["10/7/2026", "Meetings: Planning. Analyses: Table checks.", "3", "$570.00"],
        ["10/12/2026", direct_lines[2].description, "2.5", "$475.00"],
        ["10/20/2026", "Discussions: Design review.", "10", "$1,900.00"],
    ]
    assert "\n" in rows[3][1]  # the long description wraps
    assert rows[-1] == ["", "Total", "16", "$3,040.00"]

    assert "Invoice #12" in text
    assert "Date: 11/2/2026" in text
    assert "Payable To:" in text
    assert "Pat Example" in text
    assert "1 Main St" in text
    assert "555-0100" in text
    assert "For: Project work for Acme Example for month of October 2026." in text
    assert "Page 1 of" not in text
    assert "DRAFT" not in text


def test_agency_round_trip(config, agency_lines, tmp_path):
    client = config.clients["beta"]
    invoice = make_invoice(client, agency_lines, 8, date(2026, 11, 25))
    path = tmp_path / "agency.pdf"

    pdf.render(invoice, client, config.me, path, lines=agency_lines)

    rows, text = read_back(path)
    assert [one_line(cell) for cell in rows[0]] == AGENCY_HEADER
    body = [[one_line(cell) for cell in row] for row in rows[1:-4]]
    assert body == [
        ["2", "11/16/2026 - Analyses: Ticket 1001.", "$180.00", "$360.00"],
        ["3", f"11/17/2026 - {agency_lines[1].description}", "$180.00", "$540.00"],
        ["8.5", "11/18/2026 - Discussions: Load plan.", "$180.00", "$1,530.00"],
        ["7.5", "11/19/2026 - Analyses: Load tests.", "$180.00", "$1,350.00"],
    ]
    assert rows[-4:] == [
        ["", "SUBTOTAL", "", "$3,780.00"],
        ["", "TAX", "", "$0.00"],
        ["", "FREIGHT", "", "$0.00"],
        ["", "PAY THIS AMOUNT", "", "$3,780.00"],
    ]

    assert "INVOICE NUMBER 8" in text
    assert "INVOICE DATE 11/25/2026" in text
    assert "Name: Pat Example" in text
    assert "Address: 1 Main St, Anytown, ST 00000" in text
    assert "TO:" in text
    assert "Example Staffing Agency, LLC" in text
    assert "2 Main St" in text
    assert "For: Data Engineer/Architect functions for Beta Example" in text
    assert "DIRECT ALL INQUIRIES TO:" in text
    assert "MAKE ALL CHECKS PAYABLE TO:" in text
    assert "Tax ID: on file" in text
    assert "pat@example.com" in text
    assert "THANK YOU FOR YOUR BUSINESS!" in text


def forty_lines(rate):
    start = date(2026, 9, 1)
    return make_lines(
        [
            (start + timedelta(days=index), "1.5", f"Analyses: Item {index + 1}.")
            for index in range(40)
        ],
        rate,
    )


def test_direct_many_pages(config, tmp_path):
    client = config.clients["acme"]
    lines = forty_lines("190.00")
    invoice = make_invoice(client, lines, 3, date(2026, 10, 12))
    path = tmp_path / "long.pdf"

    pdf.render(invoice, client, config.me, path, lines=lines)

    pages = read_pages(path)
    count = len(pages)
    assert count > 1
    for number, (rows, text) in enumerate(pages, start=1):
        assert rows[0] == DIRECT_HEADER  # the header repeats
        assert f"Page {number} of {count}" in text
    for rows, text in pages[:-1]:
        assert "Total" not in text
        assert all(row[1] != "Total" for row in rows)
    assert pages[-1][0][-1] == ["", "Total", "60", "$11,400.00"]

    rows, _ = read_back(path)
    body = [row for row in rows if row != DIRECT_HEADER and row[1] != "Total"]
    assert [row[1] for row in body] == [line.description for line in lines]
    assert body[0][0] == "9/1/2026"
    assert body[-1][0] == "10/10/2026"


def test_agency_many_pages(config, tmp_path):
    client = config.clients["beta"]
    lines = forty_lines("180.00")
    invoice = make_invoice(client, lines, 9, date(2026, 10, 12))
    path = tmp_path / "long-agency.pdf"

    pdf.render(invoice, client, config.me, path, lines=lines)

    pages = read_pages(path)
    count = len(pages)
    assert count > 1
    for number, (rows, text) in enumerate(pages, start=1):
        assert [one_line(cell) for cell in rows[0]] == AGENCY_HEADER
        assert f"Page {number} of {count}" in text
    for _, text in pages[:-1]:
        assert "SUBTOTAL" not in text
        assert "PAY THIS AMOUNT" not in text
        assert "THANK YOU" not in text
    last_rows, last_text = pages[-1]
    assert last_rows[-1] == ["", "PAY THIS AMOUNT", "", "$10,800.00"]
    assert "THANK YOU FOR YOUR BUSINESS!" in last_text

    rows, _ = read_back(path)
    assert sum(1 for row in rows if row[0] == "1.5") == 40


def rotated_text(path):
    """Return the text of each page that is on a slope (the watermark)."""
    with pdfplumber.open(path) as document:
        return [
            "".join(char["text"] for char in page.chars if abs(char["matrix"][1]) > 0.01)
            for page in document.pages
        ]


def test_draft_watermark(config, direct_lines, tmp_path):
    client = config.clients["acme"]
    invoice = make_invoice(client, direct_lines, 12, date(2026, 11, 2))
    draft = tmp_path / "draft.pdf"
    final = tmp_path / "final.pdf"

    pdf.render(invoice, client, config.me, draft, draft=True, lines=direct_lines)
    pdf.render(invoice, client, config.me, final, lines=direct_lines)

    assert rotated_text(draft) == ["DRAFT"]
    assert rotated_text(final) == [""]


def test_draft_watermark_on_each_page(config, tmp_path):
    client = config.clients["beta"]
    lines = forty_lines("180.00")
    invoice = make_invoice(client, lines, 9, date(2026, 10, 12))
    path = tmp_path / "draft-long.pdf"

    pdf.render(invoice, client, config.me, path, True, lines=lines)

    marks = rotated_text(path)
    assert len(marks) > 1
    assert set(marks) == {"DRAFT"}


def test_smart_quotes_and_em_dash(config, tmp_path):
    client = config.clients["acme"]
    description = "Meetings: “Data team” — Pat’s review."
    lines = make_lines([(date(2026, 10, 1), "1", description)], "190.00")
    invoice = make_invoice(client, lines, 1, date(2026, 11, 2))
    path = tmp_path / "quotes.pdf"

    pdf.render(invoice, client, config.me, path, lines=lines)

    rows, _ = read_back(path)
    assert rows[1][1] == description


def test_empty_number_omits_the_number_line(config, direct_lines, agency_lines, tmp_path):
    direct = config.clients["acme"]
    invoice = make_invoice(direct, direct_lines, None, date(2026, 11, 2))
    pdf.render(invoice, direct, config.me, tmp_path / "direct.pdf", lines=direct_lines)
    _, text = read_back(tmp_path / "direct.pdf")
    assert "Invoice #" not in text
    assert "Date: 11/2/2026" in text

    agency = config.clients["beta"]
    invoice = make_invoice(agency, agency_lines, None, date(2026, 11, 25))
    pdf.render(invoice, agency, config.me, tmp_path / "agency.pdf", lines=agency_lines)
    _, text = read_back(tmp_path / "agency.pdf")
    assert "INVOICE NUMBER" not in text
    assert "INVOICE DATE 11/25/2026" in text


def test_lines_can_come_from_the_invoice(config, direct_lines, tmp_path):
    class Draft:
        number = 4
        invoice_date = date(2026, 11, 2)
        period_start = date(2026, 10, 1)
        period_end = date(2026, 10, 31)
        lines = tuple(direct_lines)

    path = tmp_path / "draft-object.pdf"
    pdf.render(Draft(), config.clients["acme"], config.me, path)

    rows, text = read_back(path)
    assert rows[-1] == ["", "Total", "16", "$3,040.00"]
    assert "Invoice #4" in text


def test_no_lines_is_an_error(config, direct_lines, tmp_path):
    client = config.clients["acme"]
    invoice = make_invoice(client, direct_lines, 1, date(2026, 11, 2))
    path = tmp_path / "none.pdf"

    with pytest.raises(ValueError, match="one line or more"):
        pdf.render(invoice, client, config.me, path)
    with pytest.raises(ValueError, match="one line or more"):
        pdf.render(invoice, client, config.me, path, lines=[])
    assert not path.exists()


def test_render_does_not_use_the_current_directory(config, direct_lines, tmp_path, monkeypatch):
    client = config.clients["acme"]
    invoice = make_invoice(client, direct_lines, 1, date(2026, 11, 2))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    path = tmp_path / "out" / "cwd.pdf"

    pdf.render(invoice, client, config.me, path, lines=direct_lines)

    assert path.is_file()
    assert list(elsewhere.iterdir()) == []
    assert (pdf.fonts_dir() / "DejaVuSans-Bold.ttf").is_file()
    assert (pdf.fonts_dir() / "LICENSE").is_file()


def test_render_replaces_the_file_and_leaves_no_temporary_file(config, direct_lines, tmp_path):
    client = config.clients["acme"]
    invoice = make_invoice(client, direct_lines, 1, date(2026, 11, 2))
    path = tmp_path / "same.pdf"
    path.write_bytes(b"old")

    pdf.render(invoice, client, config.me, path, lines=direct_lines)

    assert path.read_bytes().startswith(b"%PDF")
    assert not list(tmp_path.glob("same.pdf.*"))


def test_failed_render_keeps_the_old_file(config, direct_lines, tmp_path, monkeypatch):
    client = config.clients["acme"]
    invoice = make_invoice(client, direct_lines, 1, date(2026, 11, 2))
    path = tmp_path / "keep.pdf"
    path.write_bytes(b"old")

    def fail(source, target):
        raise PermissionError("locked")

    monkeypatch.setattr(pdf.os, "replace", fail)
    with pytest.raises(PermissionError):
        pdf.render(invoice, client, config.me, path, lines=direct_lines)

    assert path.read_bytes() == b"old"
    assert not list(tmp_path.glob("keep.pdf.*"))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.5", "0.5"),
        ("0.50", "0.5"),
        ("3", "3"),
        ("3.00", "3"),
        ("2.5", "2.5"),
        ("10", "10"),
        ("100.0", "100"),
        ("0", "0"),
        ("0.25", "0.25"),
    ],
)
def test_format_hours(value, expected):
    assert pdf.format_hours(Decimal(value)) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("3040", "$3,040.00"),
        ("95", "$95.00"),
        ("0", "$0.00"),
        ("2469135.781", "$2,469,135.78"),
        ("0.005", "$0.01"),
        ("-25", "-$25.00"),
    ],
)
def test_format_money(value, expected):
    assert pdf.format_money(Decimal(value)) == expected


def test_format_date_has_no_leading_zeros():
    assert pdf.format_date(date(2026, 1, 5)) == "1/5/2026"
    assert pdf.format_date(date(2026, 11, 25)) == "11/25/2026"


def test_format_for_line_fills_the_placeholders(config):
    client = config.clients["acme"]
    assert pdf.format_for_line(client, date(2026, 10, 1), date(2026, 10, 31)) == (
        "Project work for Acme Example for month of October 2026."
    )


def test_open_path_uses_the_given_opener(tmp_path):
    seen = []
    openfile.open_path(tmp_path / "a.pdf", opener=seen.append)
    assert seen == [str(tmp_path / "a.pdf")]


def test_default_opener_for_each_system(monkeypatch):
    started = []
    monkeypatch.setattr(openfile.subprocess, "Popen", started.append)
    monkeypatch.setattr(openfile.os, "startfile", started.append, raising=False)

    openfile.default_opener("linux")("a.pdf")
    openfile.default_opener("darwin")("b.pdf")
    openfile.default_opener("win32")("c.pdf")

    assert started == [["xdg-open", "a.pdf"], ["open", "b.pdf"], "c.pdf"]
