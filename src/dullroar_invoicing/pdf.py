"""Draw the invoice PDF with `fpdf2`. There are two layouts: `direct` and `agency`.

The page is Letter, portrait, with 0.75 in margins. The unit is the point.
The fonts come from the package location, not from the current directory.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from dullroar_invoicing.model import Client, InvoiceLine, Me

FONT = "DejaVu"
FONT_FILES = (("", "DejaVuSans.ttf"), ("B", "DejaVuSans-Bold.ttf"))

MARGIN = 54.0  # 0.75 in
BODY_PT = 10
TITLE_PT = 20
FOOTER_PT = 9
LINE_H = 13.0  # height of one text line
CELL_PAD_X = 4.0
CELL_PAD_Y = 3.0
FOOTER_Y = 36.0  # distance of the footer from the bottom of the page

_CENT = Decimal("0.01")
_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

# One column = (width in points, alignment). The sum of the widths is 504 (7 in).
_DIRECT_COLUMNS = ((80.0, "L"), (284.0, "L"), (60.0, "C"), (80.0, "R"))
_DIRECT_HEADER = ("Date", "Description", "Hours", "Amounts")
_AGENCY_COLUMNS = ((55.0, "C"), (289.0, "L"), (80.0, "R"), (80.0, "R"))
_AGENCY_HEADER = ("HOURS", "DESCRIPTION", "UNIT PRICE", "AMOUNT")


def fonts_dir() -> Path:
    """Return the folder that has the DejaVu fonts.

    An installed wheel has the fonts in the package. A source checkout has them
    in `fonts/` at the repository root.
    """
    here = Path(__file__).resolve().parent
    candidates = (here / "fonts", here.parent.parent / "fonts")
    for folder in candidates:
        if (folder / FONT_FILES[0][1]).is_file():
            return folder
    looked = ", ".join(str(folder) for folder in candidates)
    raise FileNotFoundError(f"cannot find the DejaVu fonts (looked in: {looked})")


def format_date(value: date) -> str:
    """`M/D/YYYY` without leading zeros."""
    return f"{value.month}/{value.day}/{value.year}"


def format_hours(value: Decimal) -> str:
    """Hours without trailing zeros: `0.5`, `3`, `2.5`."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def format_money(value: Decimal) -> str:
    """Money with `$` and thousands separators: `$1,520.00`."""
    cents = value.quantize(_CENT, rounding=ROUND_HALF_UP)
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents):,.2f}"


def format_for_line(client: Client, period_start: date, period_end: date) -> str:
    """Fill the placeholders of `client.for_line`."""
    return client.for_line.format(
        period_month=f"{_MONTHS[period_start.month - 1]} {period_start.year}",
        period_start=format_date(period_start),
        period_end=format_date(period_end),
    )


def render(
    invoice,
    client: Client,
    me: Me,
    path: str | Path,
    draft: bool = False,
    *,
    lines: Sequence[InvoiceLine] | None = None,
) -> Path:
    """Write the PDF of `invoice` to `path` and return the path.

    The lines come from `lines`, or from `invoice.lines` when `lines` is not given.
    The function writes a temporary file in the target folder, then replaces `path`.
    `draft=True` adds the watermark `DRAFT` to each page.
    """
    if lines is None:
        lines = getattr(invoice, "lines", None)
    if not lines:
        raise ValueError("an invoice needs one line or more")
    lines = list(lines)

    if client.layout == "agency":
        layout = _agency
    elif client.layout == "direct":
        layout = _direct
    else:
        raise ValueError(f"unknown layout '{client.layout}'")

    def draw(total_pages: int) -> _Doc:
        doc = _Doc(draft, total_pages)
        doc.add_page()
        layout(doc, invoice, client, me, lines)
        return doc

    # The footer needs the number of pages. So draw one time to count the pages,
    # and draw again with the footer when there is more than one page.
    doc = draw(0)
    if doc.page_no() > 1:
        doc = draw(doc.page_no())

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        doc.output(str(temporary))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


class _Doc(FPDF):
    """A Letter page with the DejaVu fonts. Page breaks are manual."""

    def __init__(self, draft: bool, total_pages: int = 0) -> None:
        super().__init__(orientation="portrait", unit="pt", format="letter")
        self.draft = draft
        self.total_pages = total_pages
        folder = fonts_dir()
        for style, file_name in FONT_FILES:
            self.add_font(FONT, style, str(folder / file_name))
        self.set_margins(MARGIN, MARGIN, MARGIN)
        self.set_auto_page_break(False)
        self.c_margin = CELL_PAD_X
        self.set_line_width(0.5)
        self.set_font(FONT, "", BODY_PT)

    def header(self) -> None:
        """Draw the watermark below the content of each page of a draft."""
        if not self.draft:
            return
        with self.local_context():
            self.set_font(FONT, "B", 120)
            self.set_text_color(225, 225, 225)
            width = self.get_string_width("DRAFT")
            center_x = self.w / 2
            center_y = self.h / 2
            with self.rotation(45, center_x, center_y):
                self.text(center_x - width / 2, center_y + 42, "DRAFT")

    @property
    def bottom(self) -> float:
        """The lowest y position that content can use."""
        return self.h - MARGIN

    def text_line(self, text: str, *, bold: bool = False, size: float = BODY_PT) -> None:
        """Write one line at the left margin and go to the next line."""
        self.set_font(FONT, "B" if bold else "", size)
        self.cell(0, LINE_H, _clean(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FONT, "", BODY_PT)

    def skip(self, height: float = LINE_H) -> None:
        self.set_y(self.get_y() + height)

    def footer(self) -> None:
        """Draw "Page X of Y" when the invoice has more than one page."""
        if self.total_pages < 2:
            return
        with self.local_context():
            self.set_font(FONT, "", FOOTER_PT)
            self.set_xy(MARGIN, self.h - FOOTER_Y)
            self.cell(self.epw, LINE_H, f"Page {self.page_no()} of {self.total_pages}", align="C")


class _Table:
    """A table with borders. The header row repeats on each new page."""

    def __init__(self, doc: _Doc, columns: Sequence[tuple[float, str]], header: Sequence[str]):
        self.doc = doc
        self.columns = columns
        self.header = header

    def start(self) -> None:
        self._draw(self.header, bold=True)

    def row(self, texts: Sequence[str], *, bold: bool = False) -> None:
        self.block([(texts, bold)])

    def block(self, rows: Sequence[tuple[Sequence[str], bool]]) -> None:
        """Draw rows that stay together on one page."""
        height = sum(self._measure(texts, bold)[1] for texts, bold in rows)
        if self.doc.get_y() + height > self.doc.bottom:
            self.doc.add_page()
            self.doc.set_y(MARGIN)
            self.start()
        for texts, bold in rows:
            self._draw(texts, bold=bold)

    def _measure(self, texts: Sequence[str], bold: bool) -> tuple[list[int], float]:
        """Return the number of text lines of each cell and the row height."""
        doc = self.doc
        doc.set_font(FONT, "B" if bold else "", BODY_PT)
        counts = []
        for (width, align), text in zip(self.columns, texts, strict=True):
            if not text:
                counts.append(0)
                continue
            wrapped = doc.multi_cell(width, LINE_H, text, align=align, dry_run=True, output="LINES")
            counts.append(max(1, len(wrapped)))
        return counts, max(1, *counts) * LINE_H + 2 * CELL_PAD_Y

    def _draw(self, texts: Sequence[str], *, bold: bool) -> None:
        doc = self.doc
        texts = [_clean(text) for text in texts]
        counts, height = self._measure(texts, bold)
        top = doc.get_y()
        x = doc.l_margin
        for (width, align), text, count in zip(self.columns, texts, counts, strict=True):
            doc.rect(x, top, width, height)
            if text:
                # Center the text of the cell vertically in the row.
                doc.set_xy(x, top + (height - count * LINE_H) / 2)
                doc.multi_cell(width, LINE_H, text, align=align, new_x=XPos.RIGHT, new_y=YPos.TOP)
            x += width
        doc.set_xy(doc.l_margin, top + height)
        doc.set_font(FONT, "", BODY_PT)


def _clean(text: str) -> str:
    """Make one line of text: each run of white space becomes one space."""
    return " ".join(str(text).split())


def _has_number(invoice) -> bool:
    return invoice.number is not None and str(invoice.number).strip() != ""


def _totals(lines: Sequence[InvoiceLine]) -> tuple[Decimal, Decimal]:
    hours = sum((line.hours for line in lines), Decimal("0"))
    amount = sum((line.amount for line in lines), Decimal("0"))
    return hours, amount


def _direct(doc: _Doc, invoice, client: Client, me: Me, lines: Sequence[InvoiceLine]) -> None:
    """The `direct` layout: the client gets the invoice."""
    if _has_number(invoice):
        doc.text_line(f"Invoice #{invoice.number}")
    doc.text_line(f"Date: {format_date(invoice.invoice_date)}")
    doc.skip()

    doc.text_line("Payable To:")
    doc.text_line(me.name)
    for address_line in me.address_lines:
        doc.text_line(address_line)
    if me.phone:
        doc.text_line(me.phone)
    doc.skip()

    _for_line(doc, invoice, client)
    doc.skip()

    table = _Table(doc, _DIRECT_COLUMNS, _DIRECT_HEADER)
    table.start()
    for line in lines:
        table.row(
            (
                format_date(line.date),
                line.description,
                format_hours(line.hours),
                format_money(line.amount),
            )
        )
    hours, amount = _totals(lines)
    table.row(("", "Total", format_hours(hours), format_money(amount)), bold=True)


def _agency(doc: _Doc, invoice, client: Client, me: Me, lines: Sequence[InvoiceLine]) -> None:
    """The `agency` layout: a staffing agency gets the invoice."""
    top = doc.get_y()
    right_width = 220.0
    right_x = doc.w - doc.r_margin - right_width
    left_width = doc.epw - right_width - 10

    # Left block: the name and the address of the owner.
    doc.multi_cell(
        left_width, LINE_H, _clean(f"Name: {me.name}"), align="L", new_x="LMARGIN", new_y="NEXT"
    )
    address = ", ".join(me.address_lines)
    doc.multi_cell(
        left_width, LINE_H, _clean(f"Address: {address}"), align="L", new_x="LMARGIN", new_y="NEXT"
    )
    left_bottom = doc.get_y()

    # Right block: the title, the number and the date.
    doc.set_xy(right_x, top)
    doc.set_font(FONT, "B", TITLE_PT)
    doc.cell(right_width, 2 * LINE_H, "INVOICE", align="R")
    doc.set_font(FONT, "", BODY_PT)
    y = top + 2 * LINE_H
    right_lines = []
    if _has_number(invoice):
        right_lines.append(f"INVOICE NUMBER {invoice.number}")
    right_lines.append(f"INVOICE DATE {format_date(invoice.invoice_date)}")
    for text in right_lines:
        doc.set_xy(right_x, y)
        doc.cell(right_width, LINE_H, text, align="R")
        y += LINE_H

    doc.set_xy(doc.l_margin, max(left_bottom, y) + LINE_H)
    doc.text_line("TO:")
    bill_to = client.bill_to
    if bill_to is not None:
        doc.text_line(bill_to.name)
        for address_line in bill_to.address_lines:
            doc.text_line(address_line)
    _for_line(doc, invoice, client)
    doc.skip()

    table = _Table(doc, _AGENCY_COLUMNS, _AGENCY_HEADER)
    table.start()
    for line in lines:
        table.row(
            (
                format_hours(line.hours),
                f"{format_date(line.date)} - {line.description}",
                format_money(line.rate),
                format_money(line.amount),
            )
        )
    _hours, amount = _totals(lines)
    zero = format_money(Decimal("0"))
    table.block(
        [
            (("", "SUBTOTAL", "", format_money(amount)), False),
            (("", "TAX", "", zero), False),
            (("", "FREIGHT", "", zero), False),
            (("", "PAY THIS AMOUNT", "", format_money(amount)), True),
        ]
    )

    _agency_closing(doc, me)


def _agency_closing(doc: _Doc, me: Me) -> None:
    """The two contact blocks and the thank-you line, below the table."""
    left = [me.name, me.tax_id_note, me.email]
    left = ["DIRECT ALL INQUIRIES TO:"] + [text for text in left if text]
    right = ["MAKE ALL CHECKS PAYABLE TO:", me.name, *me.address_lines]
    rows = max(len(left), len(right))
    needed = (rows + 4) * LINE_H
    if doc.get_y() + needed > doc.bottom:
        doc.add_page()
        doc.set_y(MARGIN)
    else:
        doc.skip(2 * LINE_H)

    top = doc.get_y()
    half = doc.epw / 2
    for offset, block in ((0.0, left), (half, right)):
        for index, text in enumerate(block):
            doc.set_xy(doc.l_margin + offset, top + index * LINE_H)
            doc.cell(half, LINE_H, _clean(text))

    doc.set_xy(doc.l_margin, top + (rows + 1) * LINE_H)
    doc.set_font(FONT, "B", BODY_PT)
    doc.cell(doc.epw, LINE_H, "THANK YOU FOR YOUR BUSINESS!", align="C")
    doc.set_font(FONT, "", BODY_PT)


def _for_line(doc: _Doc, invoice, client: Client) -> None:
    text = format_for_line(client, invoice.period_start, invoice.period_end)
    doc.multi_cell(
        doc.epw, LINE_H, _clean(f"For: {text}"), align="L", new_x="LMARGIN", new_y="NEXT"
    )
