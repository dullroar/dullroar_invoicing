"""Import history from the invoice PDFs that are already sent (spec 10.1 to 10.5).

`import_pdfs` reads the PDFs, checks each invoice and adds rows to
`invoices.csv` and `time/YYYY.csv`. It also makes the numbering report and the
rate proposal. A second run adds nothing. With `dry_run=True` no file changes.

The 2025 PDFs use the `direct` layout without an `Invoice #` line and the file
name `YYYY-MM-DD <client> Invoice.pdf`. A PDF that the importer
cannot read with confidence goes under "Needs review". The importer does not guess.

`plan_move_agency` and `move_agency` do the one-time move of agency invoice PDFs
into year folders (spec 10.6).
`import_sheets` reads a CSV export of one Sheets tab (spec 10.5). It adds only
the time that is not billed yet. It checks the older rows against the entries.
"""

from __future__ import annotations

import calendar
import csv
import functools
import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path, PurePosixPath

from dullroar_invoicing import describe, invoicing, pdf, periods, store, timeentries
from dullroar_invoicing.config import Config, load_config
from dullroar_invoicing.ids import new_id
from dullroar_invoicing.model import Client, PayPeriod
from dullroar_invoicing.settings import INVOICES_HEADER, INVOICING_DIR, RATES_HEADER, TIME_HEADER

REPORT_FILE = "import-report.md"
RATES_FILE = "rates.csv"

_CENT = Decimal("0.01")
_ZERO = Decimal("0")

# The header cells of each layout, in column order. Each column has the texts
# that it accepts, in lower case. The match is case-insensitive and a line
# break in a cell is a space. The 2025 PDFs have the `direct` header.
LAYOUT_HEADERS: dict[str, tuple[tuple[str, ...], ...]] = {
    "direct": (("date",), ("description",), ("hours",), ("amounts", "amount")),
    "agency": (("hours",), ("description",), ("unit price",), ("amount",)),
}
# The label of the row that has the invoice total. It is in the description column.
_FINAL_LABEL = {"direct": "total", "agency": "pay this amount"}
_AGENCY_OTHER_LABELS = ("subtotal", "tax", "freight")

# `YYYY-MM - <Label> Invoice.pdf`, `YYYY-MM <Label> Billing.pdf` (2025 naming),
# `YYYY-MM-DD - BETA Invoice[ for Beta Example].pdf`, `YYYY-MM-DD <client> Invoice.pdf`
# (2025 record) and the names that the app writes.
_NAME = re.compile(
    r"(?P<year>\d{4})-(?P<month>\d{2})(?:-(?P<day>\d{2}))?(?: -)? +(?P<label>\S.*?) +"
    r"(?:Invoice(?: for [^-]+?)?|Billing)\.pdf",
    re.IGNORECASE,
)
_US_DATE = r"(\d{1,2})/(\d{1,2})/(\d{4})"
_DIRECT_DATE = re.compile(rf"^\s*Date:\s*{_US_DATE}", re.IGNORECASE | re.MULTILINE)
_DIRECT_NUMBER = re.compile(r"\bInvoice\s*#\s*(\d+)", re.IGNORECASE)
_AGENCY_DATE = re.compile(rf"\bINVOICE\s+DATE:?\s*{_US_DATE}", re.IGNORECASE)
_AGENCY_NUMBER = re.compile(r"\bINVOICE\s+NUMBER:?\s*#?\s*(\d+)", re.IGNORECASE)
_AGENCY_LINE = re.compile(rf"{_US_DATE}\s*-\s*(.*)", re.DOTALL)
_MONEY = re.compile(r"-?\$?\s*(\d[\d,]*(?:\.\d{1,2})?)")
_HOURS = re.compile(r"\d+(?:\.\d+)?|\.\d+")
_PAGE_FOOTER = re.compile(r"Page \d+ of \d+")

# Limits of the fallback that reads words in place of a table. The unit is the point.
_LINE_TOLERANCE = 3.0
_HEADER_BAND = 20.0
_DESCRIPTION_SLACK = 2.0
_NUMBER_SLACK = 6.0


class ImporterError(Exception):
    """The import cannot run. The message is one line for the user."""


# --- File names ---------------------------------------------------------------


@dataclass(frozen=True)
class FileName:
    """The facts in the name of an invoice PDF."""

    year: int
    month: int
    day: int | None
    label: str

    def fallback_date(self) -> date:
        """The date of the name. A name without a day gives the last day of the month."""
        day = self.day or calendar.monthrange(self.year, self.month)[1]
        return date(self.year, self.month, day)


def classify_name(name: str) -> FileName | None:
    """Return the facts of an invoice file name. Return None if it is not an invoice name."""
    match = _NAME.fullmatch(name)
    if match is None:
        return None
    year, month = int(match["year"]), int(match["month"])
    day = int(match["day"]) if match["day"] else None
    try:
        date(year, month, day or 1)
    except ValueError:
        return None
    return FileName(year=year, month=month, day=day, label=match["label"].strip())


# --- Read a PDF ---------------------------------------------------------------


@dataclass(frozen=True)
class Word:
    """One word of a page with its position (from `extract_words`)."""

    text: str
    x0: float
    x1: float
    top: float
    bottom: float


@dataclass(frozen=True)
class Page:
    """The content of one PDF page: the table rows, the text and the words."""

    tables: tuple[tuple[tuple[str, ...], ...], ...] = ()
    text: str = ""
    words: tuple[Word, ...] = ()


def _extract_tables(page) -> list:
    """Return the tables of a `pdfplumber` page. Tests replace this function."""
    return page.extract_tables()


def read_pages(path: str | os.PathLike[str]) -> list[Page]:
    """Read all pages of the PDF at `path` with `pdfplumber`."""
    import pdfplumber  # lazy: the other commands do not need it

    pages = []
    with pdfplumber.open(path) as document:
        for page in document.pages:
            tables = tuple(
                tuple(tuple(cell or "" for cell in row) for row in table)
                for table in _extract_tables(page) or []
            )
            words = tuple(
                Word(
                    text=str(word["text"]),
                    x0=float(word["x0"]),
                    x1=float(word["x1"]),
                    top=float(word["top"]),
                    bottom=float(word["bottom"]),
                )
                for word in page.extract_words()
            )
            pages.append(Page(tables=tables, text=page.extract_text() or "", words=words))
    return pages


def _norm(text: str) -> str:
    """Lower case, with each run of white space (also a line break) as one space."""
    return " ".join(str(text).split()).lower()


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _find_header(row: Sequence[str]) -> tuple[str, tuple[int, ...]] | None:
    """Return `(layout, column indexes)` if the row is the header of a line-item table."""
    cells = [_norm(cell) for cell in row]
    for layout, columns in LAYOUT_HEADERS.items():
        indexes = []
        start = 0
        for accepted in columns:
            found = next((i for i in range(start, len(cells)) if cells[i] in accepted), None)
            if found is None:
                break
            indexes.append(found)
            start = found + 1
        else:
            return layout, tuple(indexes)
    return None


def _is_final(layout: str, row: Sequence[str]) -> bool:
    return _norm(row[1]) == _FINAL_LABEL[layout]


def _collect_rows(pages: Sequence[Page]) -> tuple[str, list[tuple[str, ...]], list[str]]:
    """Return `(layout, rows, problems)` of the line-item table of the PDF.

    Each row has the four cells of the layout, in the order of `LAYOUT_HEADERS`.
    A page without a usable table is read from its words (spec 14).
    The rows stop at the row that has the invoice total.
    """
    layout = ""
    columns: tuple[int, ...] = ()
    rows: list[tuple[str, ...]] = []
    problems: list[str] = []
    done = False
    for page in pages:
        if done:
            break
        used = False
        for table in page.tables:
            for row in table:
                if done:
                    break
                header = _find_header(row)
                if header is not None:
                    if layout and header[0] != layout:
                        problems.append("The PDF has the table headers of two layouts.")
                        done = True
                        break
                    layout, columns = header
                    used = True
                    continue
                if not columns or len(row) <= max(columns):
                    continue
                cells = tuple(row[index] for index in columns)
                rows.append(cells)
                used = True
                done = _is_final(layout, cells)
        if used or done:
            continue
        found = _rows_from_words(page.words)
        if found is None:
            continue
        word_layout, word_rows, word_problems = found
        if layout and word_layout != layout:
            problems.append("The PDF has the table headers of two layouts.")
            break
        layout = word_layout
        problems.extend(word_problems)
        for cells in word_rows:
            rows.append(cells)
            if _is_final(layout, cells):
                done = True
                break
    return layout, rows, problems


# --- Fallback: read the table from the words -----------------------------------


@dataclass(frozen=True)
class _Box:
    x0: float
    x1: float
    bottom: float


def _header_from_words(words: Sequence[Word]) -> tuple[str, list[_Box]] | None:
    """Find the header words of a layout on one text band. Return the column boxes."""
    for layout, columns in LAYOUT_HEADERS.items():
        first_tokens = {accepted.split()[0] for accepted in columns[0]}
        starts = sorted(
            (word for word in words if word.text.lower() in first_tokens),
            key=lambda word: (word.top, word.x0),
        )
        for start in starts:
            band = [word for word in words if abs(word.top - start.top) <= _HEADER_BAND]
            boxes = _header_boxes(columns, band, start)
            if boxes is not None:
                return layout, boxes
    return None


def _distance(word: Word, other: Word) -> float:
    return abs(word.x0 - other.x0) + abs(word.top - other.top)


def _header_boxes(
    columns: Sequence[Sequence[str]], band: Sequence[Word], start: Word
) -> list[_Box] | None:
    boxes = [_Box(start.x0, start.x1, start.bottom)]
    for accepted in columns[1:]:
        box = None
        for text in accepted:
            tokens = text.split()
            heads = sorted(
                (w for w in band if w.text.lower() == tokens[0] and w.x0 > boxes[-1].x0),
                key=lambda word: word.x0,
            )
            if not heads:
                continue
            parts = [heads[0]]
            for token in tokens[1:]:
                others = [w for w in band if w.text.lower() == token and w.x0 > boxes[-1].x0]
                if not others:
                    break
                parts.append(min(others, key=functools.partial(_distance, heads[0])))
            else:
                box = _Box(
                    min(word.x0 for word in parts),
                    max(word.x1 for word in parts),
                    max(word.bottom for word in parts),
                )
                break
        if box is None:
            return None
        boxes.append(box)
    return boxes


@dataclass
class _TextLine:
    top: float
    cells: tuple[list[Word], list[Word], list[Word], list[Word]]

    def text(self, column: int) -> str:
        return " ".join(word.text for word in sorted(self.cells[column], key=lambda w: w.x0))

    def full(self) -> str:
        return " ".join(text for text in (self.text(column) for column in range(4)) if text)


def _rows_from_words(
    words: Sequence[Word],
) -> tuple[str, list[tuple[str, ...]], list[str]] | None:
    """Read the line-item table of one page from its words.

    The x positions of the header words give the columns. In each layout the
    second column is the description: its text starts at the left. The other
    columns are narrow. A row is the text line that has the amount, with the
    description lines above and below it. The amount is at the vertical middle
    of its description. A row that does not agree with this rule is a problem.
    Return None if the page has no header.
    """
    header = _header_from_words(words)
    if header is None:
        return None
    layout, boxes = header
    bounds = (
        boxes[1].x0 - _DESCRIPTION_SLACK,
        boxes[2].x0 - _NUMBER_SLACK,
        (boxes[2].x1 + boxes[3].x0) / 2,
    )
    header_bottom = max(box.bottom for box in boxes)

    lines: list[_TextLine] = []
    below = sorted(
        (word for word in words if word.top >= header_bottom - _LINE_TOLERANCE),
        key=lambda word: (word.top, word.x0),
    )
    for word in below:
        if not lines or word.top - lines[-1].top > _LINE_TOLERANCE:
            lines.append(_TextLine(word.top, ([], [], [], [])))
        column = sum(1 for bound in bounds if word.x0 >= bound)
        lines[-1].cells[column].append(word)

    # The text below the row of the invoice total is not part of the table.
    for index, line in enumerate(lines):
        if line.cells[3] and _norm(line.text(1)) == _FINAL_LABEL[layout]:
            lines = lines[: index + 1]
            break

    rows: list[tuple[str, ...]] = []
    problems: list[str] = []
    pending: list[_TextLine] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if not line.cells[3]:
            pending.append(line)
            continue
        after: list[_TextLine] = []
        if pending:
            limit = 2 * line.top - pending[0].top + _LINE_TOLERANCE
            while index < len(lines) and not lines[index].cells[3] and lines[index].top <= limit:
                after.append(lines[index])
                index += 1
        group = [*pending, line, *after]
        cells = tuple(
            " ".join(text for text in (part.text(column) for part in group) if text)
            for column in range(4)
        )
        balanced = len(pending) == len(after) and all(
            abs((above.top + under.top) / 2 - line.top) <= _LINE_TOLERANCE
            for above, under in zip(pending, reversed(after), strict=True)
        )
        if not balanced:
            problems.append(f"The text lines of a table row cannot be grouped: {_row_text(cells)}")
        rows.append(cells)
        pending = []
    # A page of a long invoice has the footer "Page X of Y" below the table.
    pending = [line for line in pending if not _PAGE_FOOTER.fullmatch(line.full())]
    if pending:
        text = " ".join(line.full() for line in pending)
        problems.append(f"Text below the table rows cannot be grouped: {text}")
    return layout, rows, problems


# --- Parse an invoice -----------------------------------------------------------


@dataclass(frozen=True)
class Line:
    """One line of an invoice PDF. `description` is the text as printed, on one line."""

    date: date
    hours: Decimal
    description: str
    rate: Decimal
    amount: Decimal


@dataclass
class Parsed:
    """The content of one invoice PDF.

    `failures` stop the import of the invoice unless the user accepts the
    warnings. `notes` are only reported.
    """

    layout: str = ""
    number: int | None = None
    invoice_date: date | None = None
    lines: list[Line] = field(default_factory=list)
    total_hours: Decimal | None = None
    total_amount: Decimal | None = None
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _us_date(month: str, day: str, year: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _parse_date(text: str) -> date | None:
    match = re.fullmatch(_US_DATE, text.strip())
    return _us_date(*match.groups()) if match else None


def _parse_money(text: str) -> Decimal | None:
    match = _MONEY.fullmatch(text.strip())
    if match is None:
        return None
    try:
        value = Decimal(match.group(1).replace(",", ""))
    except InvalidOperation:
        return None
    return -value if text.strip().startswith("-") else value


def _parse_hours(text: str) -> Decimal | None:
    if not _HOURS.fullmatch(text.strip()):
        return None
    try:
        return Decimal(text.strip())
    except InvalidOperation:
        return None


def _to_cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _row_text(cells: Sequence[str]) -> str:
    return " | ".join(_one_line(cell) for cell in cells)


def _direct_rows(rows: Iterable[Sequence[str]], parsed: Parsed) -> None:
    for cells in rows:
        day_text, description, hours_text, amount_text = (cell.strip() for cell in cells)
        if not (day_text or description or hours_text or amount_text):
            continue
        hours = _parse_hours(hours_text)
        amount = _parse_money(amount_text)
        if not day_text and _norm(description) == _FINAL_LABEL["direct"]:
            if hours is None or amount is None:
                parsed.failures.append(f"The Total row cannot be read: {_row_text(cells)}")
            parsed.total_hours, parsed.total_amount = hours, amount
            continue
        day = _parse_date(day_text)
        if day is None or hours is None or amount is None or hours <= 0:
            parsed.failures.append(f"A table row cannot be read: {_row_text(cells)}")
            continue
        parsed.lines.append(
            Line(day, hours, _one_line(description), _to_cents(amount / hours), amount)
        )


def _agency_rows(rows: Iterable[Sequence[str]], parsed: Parsed) -> None:
    for cells in rows:
        hours_text, description, rate_text, amount_text = (cell.strip() for cell in cells)
        if not (hours_text or description or rate_text or amount_text):
            continue
        amount = _parse_money(amount_text)
        label = _norm(description)
        if not hours_text and label in _AGENCY_OTHER_LABELS:
            continue
        if not hours_text and label == _FINAL_LABEL["agency"]:
            if amount is None:
                parsed.failures.append(f"The total row cannot be read: {_row_text(cells)}")
            parsed.total_amount = amount
            continue
        match = _AGENCY_LINE.fullmatch(_one_line(description))
        day = _us_date(*match.groups()[:3]) if match else None
        hours = _parse_hours(hours_text)
        rate = _parse_money(rate_text)
        if day is None or hours is None or rate is None or amount is None or hours <= 0:
            parsed.failures.append(f"A table row cannot be read: {_row_text(cells)}")
            continue
        parsed.lines.append(Line(day, hours, match.group(4).strip(), rate, amount))


def parse_pages(pages: Sequence[Page], name: FileName) -> Parsed:
    """Read the invoice from the pages of its PDF and check its arithmetic (spec 10.2)."""
    parsed = Parsed()
    layout, rows, problems = _collect_rows(pages)
    parsed.failures.extend(problems)
    if not layout:
        parsed.failures.append("No line-item table with a known header was found.")
        return parsed
    parsed.layout = layout
    text = "\n".join(page.text for page in pages)

    if layout == "direct":
        _direct_rows(rows, parsed)
        date_match, number_match = _DIRECT_DATE.search(text), _DIRECT_NUMBER.search(text)
    else:
        _agency_rows(rows, parsed)
        date_match, number_match = _AGENCY_DATE.search(text), _AGENCY_NUMBER.search(text)
    if number_match:
        parsed.number = int(number_match.group(1))
    if date_match:
        parsed.invoice_date = _us_date(*date_match.groups())
    if parsed.invoice_date is None:
        parsed.invoice_date = name.fallback_date()
        parsed.notes.append(
            "The PDF has no invoice date line. The date "
            f"{parsed.invoice_date.isoformat()} comes from the file name."
        )

    if not parsed.lines:
        parsed.failures.append("The table has no line that can be read.")
        return parsed
    for line in parsed.lines:
        if _to_cents(line.hours * line.rate) != line.amount:
            parsed.failures.append(
                f"Line {line.date.isoformat()}: {pdf.format_hours(line.hours)} hours x "
                f"{pdf.format_money(line.rate)} is not {pdf.format_money(line.amount)}."
            )
    amount = sum((line.amount for line in parsed.lines), _ZERO)
    hours = sum((line.hours for line in parsed.lines), _ZERO)
    if parsed.total_amount is None:
        parsed.failures.append("The table has no total row that can be read.")
    elif parsed.total_amount != amount:
        parsed.failures.append(
            f"The sum of the lines {pdf.format_money(amount)} is not the total "
            f"{pdf.format_money(parsed.total_amount)}."
        )
    if parsed.total_hours is not None and parsed.total_hours != hours:
        parsed.failures.append(
            f"The sum of the hours {pdf.format_hours(hours)} is not the total "
            f"{pdf.format_hours(parsed.total_hours)}."
        )
    return parsed


def parse_pdf(path: str | os.PathLike[str], name: FileName) -> Parsed:
    """Read the invoice PDF at `path`. A file that cannot be opened is a failure."""
    try:
        pages = read_pages(path)
    except Exception as error:  # `pdfplumber` raises many types for a bad file.
        parsed = Parsed()
        parsed.failures.append(f"The PDF cannot be read: {_one_line(str(error)) or 'error'}")
        return parsed
    return parse_pages(pages, name)


def _span_warning(
    client: Client, lines: Sequence[Line], pay_periods: Sequence[PayPeriod]
) -> str | None:
    """Return a warning if the line dates are not in one month or one pay period."""
    first = min(line.date for line in lines)
    last = max(line.date for line in lines)
    span = f"The line dates {first.isoformat()} to {last.isoformat()}"
    if client.cadence == "monthly":
        if (first.year, first.month) != (last.year, last.month):
            return f"{span} are not in one month."
        return None
    week = timedelta(days=7)
    candidates = list(pay_periods)
    try:
        candidates.append(periods.period_for(first, pay_periods))
    except periods.PeriodError:
        pass
    for period in candidates:
        if period.period_start - week <= first and last <= period.period_end + week:
            return None
    return f"{span} are not in one pay period (7 days before or after are permitted)."


# --- Numbering report (spec 10.3) -----------------------------------------------


@dataclass(frozen=True)
class Numbering:
    """The invoice numbers of one client, in the order of the invoice date."""

    client: str
    numbers: tuple[int, ...]
    duplicates: tuple[int, ...]
    gaps: tuple[int, ...]

    @property
    def next_number(self) -> int:
        return max(self.numbers) + 1


def numbering_report(invoice_rows: Iterable[dict[str, str]]) -> list[Numbering]:
    """Return the number sequence of each client that has numbers.

    The function only reads the rows. It flags the numbers that occur more than
    one time and the numbers that are absent between the lowest and the highest.
    A void invoice is not in the sequence.
    """
    by_client: dict[str, list[tuple[str, int]]] = {}
    for row in invoice_rows:
        number = row.get("number", "").strip()
        if row.get("status") == "void" or not number.isdecimal():
            continue
        by_client.setdefault(row["client"], []).append((row["invoice_date"], int(number)))
    found = []
    for client, pairs in by_client.items():
        numbers = tuple(number for _, number in sorted(pairs))
        present = set(numbers)
        duplicates = tuple(sorted(n for n in present if numbers.count(n) > 1))
        gaps = tuple(n for n in range(min(present), max(present)) if n not in present)
        found.append(Numbering(client, numbers, duplicates, gaps))
    return found


# --- Rate proposal (spec 10.4) ---------------------------------------------------


def rate_change_points(observed: Iterable[tuple[date, Decimal]]) -> list[tuple[date, Decimal]]:
    """Return `(effective_from, rate)` for each change of the rate of one client.

    `observed` has the date and the rate of each imported line. If a month has
    one rate, the change point is the first day of that month. If the rate
    changes in a month, the change point is the date of the first line that has
    the new rate.
    """
    ordered = sorted(set(observed))
    by_month: dict[tuple[int, int], set[Decimal]] = {}
    for day, rate in ordered:
        by_month.setdefault((day.year, day.month), set()).add(rate)
    points: list[tuple[date, Decimal]] = []
    current: Decimal | None = None
    for day, rate in ordered:
        if rate == current:
            continue
        one_rate = len(by_month[(day.year, day.month)]) == 1
        points.append((day.replace(day=1) if one_rate else day, rate))
        current = rate
    return points


def _rate_table(rows: Iterable[dict[str, str]]) -> dict[str, dict[date, Decimal]]:
    table: dict[str, dict[date, Decimal]] = {}
    for row in rows:
        try:
            start = date.fromisoformat(row["effective_from"])
            rate = Decimal(row["hourly_rate"])
        except (ValueError, InvalidOperation):
            continue
        table.setdefault(row["client"], {}).setdefault(start, rate)
    return table


def _propose_rates(
    observed: dict[str, list[tuple[date, Decimal]]],
    rate_rows: Sequence[dict[str, str]],
    seed: bool,
    dry_run: bool,
) -> tuple[list[dict[str, str]], list[str]]:
    """Return the new `rates.csv` rows and the report lines of the rate proposal.

    A row that is in `rates.csv` is never changed. A change point is added only
    if `rates.csv` does not give that rate on that date already.
    """
    table = _rate_table(rate_rows)
    new_rows: list[dict[str, str]] = []
    report: list[str] = []
    for client, pairs in observed.items():
        known = table.setdefault(client, {})
        for start, rate in rate_change_points(pairs):
            text = f"- {client}: {_to_cents(rate):f} from {start.isoformat()}."
            if start in known:
                if known[start] != rate:
                    text += (
                        f" rates.csv has {_to_cents(known[start]):f} from that date."
                        " The row was not changed. Correct it by hand."
                    )
                else:
                    text += " rates.csv has this row."
                report.append(text)
                continue
            before = max((day for day in known if day <= start), default=None)
            if before is not None and known[before] == rate:
                report.append(
                    f"{text} rates.csv gives this rate already (from {before.isoformat()})."
                )
                continue
            if not seed:
                report.append(f"{text} It is not in rates.csv. Use --seed-rates to add it.")
                continue
            known[start] = rate
            new_rows.append(
                {
                    "client": client,
                    "effective_from": start.isoformat(),
                    "hourly_rate": f"{_to_cents(rate):f}",
                }
            )
            report.append(f"{text} {'It would be added' if dry_run else 'Added'} to rates.csv.")
    return new_rows, report


# --- Import ---------------------------------------------------------------------


@dataclass
class ImportResult:
    """What one run of `import_pdfs` did. The paths are relative to the data root."""

    dry_run: bool = False
    report: str = ""
    report_path: Path | None = None
    invoices: list[dict[str, str]] = field(default_factory=list)  # new `invoices.csv` rows
    entries: list[dict[str, str]] = field(default_factory=list)  # new time entry rows
    already: list[str] = field(default_factory=list)
    needs_review: dict[str, list[str]] = field(default_factory=dict)
    accepted: dict[str, list[str]] = field(default_factory=dict)
    not_recognized: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    numbering: list[Numbering] = field(default_factory=list)
    rates: list[dict[str, str]] = field(default_factory=list)  # new `rates.csv` rows
    rate_lines: list[str] = field(default_factory=list)


def report_path(data_root: str | os.PathLike[str]) -> Path:
    """Return the path of the import report in the data root."""
    return Path(data_root) / INVOICING_DIR / REPORT_FILE


def read_report(data_root: str | os.PathLike[str]) -> str:
    """Return the text of the last import report."""
    path = report_path(data_root)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ImporterError(
            f"There is no import report ({path}). Run 'inv import pdfs' first."
        ) from None


def _absolute(path: str | os.PathLike[str]) -> Path:
    return Path(os.path.abspath(path))


def _find_files(root: Path, paths: Sequence[str | os.PathLike[str]], config: Config) -> list[Path]:
    """Return the PDF files of the paths, in name order. A folder includes its subfolders."""
    if paths:
        sources = [_absolute(path) for path in paths]
        for source in sources:
            if not source.exists():
                raise ImporterError(f"The path '{source}' does not exist.")
    else:
        sources = [root / client.pdf_folder for client in config.clients.values()]
        sources = [source for source in sources if source.is_dir()]
    files: set[Path] = set()
    for source in sources:
        if source.is_dir():
            files.update(
                path
                for path in source.rglob("*")
                if path.is_file() and path.suffix.lower() == ".pdf"
            )
        else:
            files.add(source)
    return sorted(files)


def _client_of(relative: PurePosixPath, config: Config) -> Client | None:
    """Return the client whose `pdf_folder` contains the file."""
    parts = tuple(part.casefold() for part in relative.parts)
    for client in config.clients.values():
        folder = tuple(part.casefold() for part in PurePosixPath(client.pdf_folder).parts)
        if folder and parts[: len(folder)] == folder and len(parts) > len(folder):
            return client
    return None


def _hours_key(hours: Decimal) -> str:
    return f"{hours.normalize():f}"


def _entry_key(client: str, day: str, hours: Decimal, description: str) -> tuple[str, ...]:
    return (client, day, _hours_key(hours), _norm(description))


def _new_id(used: set[str]) -> str:
    while True:
        candidate = new_id()
        if candidate not in used:
            used.add(candidate)
            return candidate


def import_pdfs(
    data_root: str | os.PathLike[str],
    paths: Sequence[str | os.PathLike[str]] = (),
    *,
    client: str | None = None,
    dry_run: bool = False,
    accept_warnings: bool = False,
    seed_rates: bool = False,
    today: date | None = None,
    config: Config | None = None,
) -> ImportResult:
    """Import the invoice PDFs of `paths` and return what was done (spec 10.2).

    With no path, the function uses the `pdf_folder` of each client. A file
    must be in the data root, because `pdf_path` is relative to the data root.
    `client` gives the client key for all files. Without it, the folder of the
    file gives the client. With `dry_run=True` no file changes.
    """
    root = _absolute(data_root)
    cfg = config or load_config(root / INVOICING_DIR / "config.yaml")
    if client is not None and client not in cfg.clients:
        known = ", ".join(cfg.clients)
        raise ImporterError(f"Unknown client '{client}'. The clients are: {known}.")
    result = ImportResult(dry_run=dry_run)

    invoices_file = invoicing.invoices_path(root)
    old_invoices = store.read_rows(invoices_file, INVOICES_HEADER)
    invoice_rows = [dict(row) for row in old_invoices]
    seen_names = {
        (row["client"], PurePosixPath(row["pdf_path"]).name.casefold()) for row in invoice_rows
    }
    used_ids = {row["invoice_id"] for row in invoice_rows}

    time_dir = root / INVOICING_DIR / store.TIME_DIR
    old_time: dict[Path, list[dict[str, str]]] = {}
    if time_dir.is_dir():
        for path in sorted(time_dir.iterdir()):
            if path.is_file() and re.fullmatch(r"\d{4}\.csv", path.name):
                old_time[path] = store.read_rows(path, TIME_HEADER)
    new_time = {path: [dict(row) for row in rows] for path, rows in old_time.items()}
    entry_index: dict[tuple[str, ...], dict[str, str]] = {}
    for rows in new_time.values():
        for row in rows:
            used_ids.add(row["id"])
            try:
                key = _entry_key(
                    row["client"], row["date"], Decimal(row["hours"]), row["description"]
                )
            except InvalidOperation:
                continue
            entry_index.setdefault(key, row)

    pay_periods: list[PayPeriod] = []
    try:
        pay_periods = periods.load_pay_periods(root)
    except (store.StoreError, periods.PeriodError):
        result.notes.append("pay_periods.csv cannot be read. The pay period check was not done.")

    observed: dict[str, list[tuple[date, Decimal]]] = {}
    for file in _find_files(root, paths, cfg):
        try:
            relative = PurePosixPath(file.relative_to(root).as_posix())
        except ValueError:
            result.not_recognized[str(file)] = "The file is not in the data root."
            continue
        shown = relative.as_posix()
        name = classify_name(file.name)
        if name is None:
            result.not_recognized[shown] = "The file name is not an invoice name."
            continue
        owner = cfg.clients[client] if client is not None else _client_of(relative, cfg)
        if owner is None:
            result.not_recognized[shown] = (
                "The folder is not the pdf_folder of a client. Use --client."
            )
            continue

        parsed = parse_pdf(file, name)
        is_known = (owner.key, file.name.casefold()) in seen_names
        if parsed.failures and (not accept_warnings or not parsed.lines):
            if is_known:
                result.already.append(shown)
            else:
                result.needs_review[shown] = parsed.failures
            continue
        if not parsed.failures:  # An invoice with a failure gives no rate.
            rates_seen = observed.setdefault(owner.key, [])
            rates_seen.extend((line.date, line.rate) for line in parsed.lines)
        if is_known:
            result.already.append(shown)
            continue
        if parsed.failures:
            result.accepted[shown] = parsed.failures
        result.notes.extend(f"`{shown}`: {note}" for note in parsed.notes)
        warning = _span_warning(owner, parsed.lines, pay_periods)
        if warning:
            result.notes.append(f"`{shown}`: {warning}")

        invoice_id = _new_id(used_ids)
        for line in parsed.lines:
            sections, leftover = describe.parse(line.description, cfg.categories)
            description = describe.compose(sections, cfg.categories, leftover)
            day = line.date.isoformat()
            if leftover:
                result.notes.append(
                    f"`{shown}`: line {day} has text without a category: '{leftover}'."
                )
            key = _entry_key(owner.key, day, line.hours, description)
            existing = entry_index.get(key)
            if existing is not None:
                if not existing["invoice_id"]:
                    existing["invoice_id"] = invoice_id
                else:
                    result.notes.append(
                        f"`{shown}`: line {day} is the same as the time entry '{existing['id']}' "
                        f"of the invoice '{existing['invoice_id']}'. No entry was added."
                    )
                continue
            row = {
                "id": _new_id(used_ids),
                "date": day,
                "client": owner.key,
                "hours": timeentries.format_hours(line.hours),
                "description": description,
                "invoice_id": invoice_id,
            }
            new_time.setdefault(time_dir / f"{line.date.year:04d}.csv", []).append(row)
            entry_index[key] = row
            result.entries.append(row)

        rates = {line.rate for line in parsed.lines}
        hours = sum((line.hours for line in parsed.lines), _ZERO)
        amount = parsed.total_amount
        if amount is None:
            amount = sum((line.amount for line in parsed.lines), _ZERO)
        invoice_row = {
            "invoice_id": invoice_id,
            "client": owner.key,
            "number": "" if parsed.number is None else str(parsed.number),
            "invoice_date": parsed.invoice_date.isoformat(),
            "period_start": min(line.date for line in parsed.lines).isoformat(),
            "period_end": max(line.date for line in parsed.lines).isoformat(),
            "hours": timeentries.format_hours(hours),
            "rate": f"{_to_cents(rates.pop()):f}" if len(rates) == 1 else "",
            "amount": f"{_to_cents(amount):f}",
            "pdf_path": shown,
            "sent_date": parsed.invoice_date.isoformat(),
            "paid_date": "",
            "status": "final",
            "source": "import",
        }
        invoice_rows.append(invoice_row)
        seen_names.add((owner.key, file.name.casefold()))
        result.invoices.append(invoice_row)

    rates_file = root / INVOICING_DIR / RATES_FILE
    old_rates = store.read_rows(rates_file, RATES_HEADER)
    result.rates, result.rate_lines = _propose_rates(observed, old_rates, seed_rates, dry_run)
    result.numbering = numbering_report(invoice_rows)
    result.report = _report(result, today or date.today())

    if not dry_run:
        writes = [
            (path, TIME_HEADER, old_time.get(path, []), rows)
            for path, rows in new_time.items()
            if rows != old_time.get(path, [])
        ]
        if result.invoices:
            writes.append((invoices_file, INVOICES_HEADER, old_invoices, invoice_rows))
        if result.rates:
            writes.append((rates_file, RATES_HEADER, old_rates, [*old_rates, *result.rates]))
        invoicing._write_with_roll_back(writes, store.atomic_write_csv)
        result.report_path = report_path(root)
        _write_text(result.report_path, result.report)
    return result


def _write_text(path: Path, text: str) -> None:
    """Write a text file: a temporary file first, then replace the target."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


# --- Agency folder move -------------------------------------------------------


@dataclass(frozen=True)
class Move:
    """One file of the agency folder move. The paths are relative to the data root."""

    source: str
    target: str
    blocked: str = ""  # The reason why the file cannot move. Empty if it can move.


def _agency_client(config: Config) -> Client:
    """Return the agency client. Refuse an ambiguous configuration."""
    clients = [client for client in config.clients.values() if client.layout == "agency"]
    if len(clients) != 1:
        raise ImporterError("The folder move needs exactly one client with layout 'agency'.")
    return clients[0]


def plan_move_agency(data_root: str | os.PathLike[str], config: Config | None = None) -> list[Move]:
    """Return the moves of agency invoice PDFs into year folders. Change nothing.

    Only the files `YYYY-MM-DD - <file_label> Invoice*.pdf` in the folder root are
    in the plan. The target is `<folder>/YYYY/<same name>`. A file whose target
    exists already is in the plan as blocked, because a move must not replace a file.
    """
    root = _absolute(data_root)
    cfg = config or load_config(root / INVOICING_DIR / "config.yaml")
    client = _agency_client(cfg)
    folder = PurePosixPath(client.pdf_folder).as_posix()
    name_pattern = re.compile(
        rf"(?P<day>(?P<year>\d{{4}})-\d{{2}}-\d{{2}}) - "
        rf"{re.escape(client.file_label)} Invoice.*\.pdf",
        re.IGNORECASE | re.DOTALL,
    )
    source_dir = root / folder
    if not source_dir.is_dir():
        return []
    moves = []
    for path in sorted(source_dir.iterdir()):
        match = name_pattern.fullmatch(path.name)
        if match is None or not path.is_file():
            continue
        try:
            date.fromisoformat(match["day"])
        except ValueError:
            continue
        target = f"{folder}/{match['year']}/{path.name}"
        blocked = "The target file exists already." if (root / target).exists() else ""
        moves.append(Move(source=f"{folder}/{path.name}", target=target, blocked=blocked))
    return moves


def move_agency(data_root: str | os.PathLike[str], config: Config | None = None) -> list[Move]:
    """Move agency invoice PDFs into year folders and update `pdf_path` in `invoices.csv`.

    Return the plan. The moves that are not blocked were done. If a move or the
    write of `invoices.csv` fails, the files that moved go back and the error
    is raised again. A second run moves nothing.
    """
    root = _absolute(data_root)
    plan = plan_move_agency(root, config)
    moves = [move for move in plan if not move.blocked]
    if not moves:
        return plan

    invoices_file = invoicing.invoices_path(root)
    old_rows = store.read_rows(invoices_file, INVOICES_HEADER)
    targets = {move.source.casefold(): move.target for move in moves}
    new_rows = []
    for row in old_rows:
        key = row["pdf_path"].replace("\\", "/").casefold()
        new_rows.append({**row, "pdf_path": targets[key]} if key in targets else dict(row))

    done: list[Move] = []

    def undo() -> None:
        while done:
            move = done[-1]
            os.replace(root / move.target, root / move.source)
            done.pop()

    try:
        for move in moves:
            (root / move.target).parent.mkdir(parents=True, exist_ok=True)
            os.replace(root / move.source, root / move.target)
            done.append(move)
    except OSError:
        undo()
        raise
    if new_rows != old_rows:
        invoicing._write_with_roll_back(
            [(invoices_file, INVOICES_HEADER, old_rows, new_rows)], store.atomic_write_csv, undo
        )
    return plan


# --- Report ---------------------------------------------------------------------


def _invoice_text(row: dict[str, str]) -> str:
    number = f"number {row['number']}" if row["number"] else "no number"
    return (
        f"- `{row['pdf_path']}`: {row['client']}, {number}, date {row['invoice_date']}, "
        f"{row['hours']} hours, {pdf.format_money(Decimal(row['amount']))}."
    )


def _section(title: str, lines: Sequence[str]) -> list[str]:
    return [f"## {title}", "", *(lines or ["- None."]), ""]


def _report(result: ImportResult, today: date) -> str:
    """Return the import report as Markdown."""
    mode = "dry run (no file was changed)" if result.dry_run else "import"
    out = ["# Import report", "", f"Date: {today.isoformat()}. Mode: {mode}.", ""]

    imported = [_invoice_text(row) for row in result.invoices]
    if imported:
        imported.append(f"- Time entries: {len(result.entries)}.")
    out += _section("Would import" if result.dry_run else "Imported", imported)
    out += _section("Already imported", [f"- `{name}`" for name in result.already])

    review = []
    for name, failures in result.needs_review.items():
        review.append(f"- `{name}`: not imported.")
        review.extend(f"  - {failure}" for failure in failures)
    for name, failures in result.accepted.items():
        review.append(f"- `{name}`: imported, because the warnings were accepted.")
        review.extend(f"  - {failure}" for failure in failures)
    out += _section("Needs review", review)

    out += _section(
        "Not an invoice / not recognized",
        [f"- `{name}`: {reason}" for name, reason in result.not_recognized.items()],
    )
    out += _section("Notes", [f"- {note}" for note in result.notes])

    numbering = []
    for item in result.numbering:
        sequence = ", ".join(str(number) for number in item.numbers)
        numbering.append(f"- {item.client}: {sequence}. The next number is {item.next_number}.")
        for number in item.duplicates:
            numbering.append(f"  - Duplicate: the number {number} occurs more than one time.")
        for number in item.gaps:
            numbering.append(f"  - Gap: the number {number} is not there.")
    if numbering:
        numbering.append("- The import never changes a number.")
    out += _section("Numbering", numbering)

    out += _section("Rates", result.rate_lines)
    return "\n".join(out).rstrip("\n") + "\n"


# --- Sheets import (spec 10.5) ----------------------------------------------------

# The columns of a Sheets tab export. `Amount` is only compared. `Month` is not used.
SHEETS_COLUMNS = ("Date", "Description", "Hours", "Amount", "Month")
_SHEETS_NEEDED = ("date", "description", "hours")
_SHEETS_TOTAL_LABELS = ("", "total", "totals", "subtotal")
_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")


@dataclass(frozen=True)
class SheetRow:
    """One time row of a Sheets export. `number` is the row number in the file."""

    number: int
    date: date
    hours: Decimal
    description: str
    amount_text: str = ""


@dataclass
class SheetsResult:
    """What one run of `import_sheets` did."""

    client: str = ""
    source: str = ""
    dry_run: bool = False
    report: str = ""
    report_path: Path | None = None
    cutoff: date | None = None  # the `period_end` of the last imported invoice
    entries: list[dict[str, str]] = field(default_factory=list)  # new time entry rows
    already: list[int] = field(default_factory=list)  # row numbers that are entries already
    checked: int = 0  # the number of rows on or before the cutoff
    mismatches: list[str] = field(default_factory=list)  # by date and hours
    amounts: list[str] = field(default_factory=list)  # `Amount` cells that do not agree
    needs_review: list[str] = field(default_factory=list)  # rows that cannot be read
    notes: list[str] = field(default_factory=list)


def _sheet_date(text: str) -> date | None:
    """Read `M/D/YYYY` or `YYYY-MM-DD`. A date without a year is not read."""
    day = _parse_date(text)
    if day is not None:
        return day
    match = _ISO_DATE.fullmatch(text.strip())
    if match is None:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def read_sheet(path: str | os.PathLike[str]) -> tuple[list[SheetRow], list[str]]:
    """Read the CSV export at `path`. Return `(rows, problems)`.

    The header is the first row that has the cells `Date`, `Description` and
    `Hours` (the case is ignored). An empty row and a total row are skipped. A
    row that cannot be read is a problem. The rows keep the order of the file.
    """
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            records = list(csv.reader(handle))
    except FileNotFoundError:
        raise ImporterError(f"The file '{path}' does not exist.") from None
    except (UnicodeDecodeError, csv.Error) as error:
        raise ImporterError(f"The file '{path}' is not a CSV file in UTF-8 ({error}).") from None

    columns: dict[str, int] = {}
    rows: list[SheetRow] = []
    problems: list[str] = []
    for number, record in enumerate(records, start=1):
        if not columns:
            cells = [_norm(cell) for cell in record]
            if all(name in cells for name in _SHEETS_NEEDED):
                columns = {name: cells.index(name) for name in set(cells) if name}
            continue

        def cell(
            name: str, record: Sequence[str] = record, columns: dict[str, int] = columns
        ) -> str:
            index = columns.get(name)
            return record[index].strip() if index is not None and index < len(record) else ""

        day_text, hours_text = cell("date"), cell("hours")
        description, amount_text = _one_line(cell("description")), cell("amount")
        if not (day_text or hours_text or description or amount_text):
            continue
        if not day_text and (not hours_text or _norm(description) in _SHEETS_TOTAL_LABELS):
            continue  # A label row or a total row.
        day = _sheet_date(day_text)
        hours = _parse_hours(hours_text)
        if day is None or hours is None or not _ZERO < hours < 10000:
            shown = _row_text((day_text, description, hours_text, amount_text))
            problems.append(f"Row {number} cannot be read: {shown}")
            continue
        rows.append(SheetRow(number, day, hours, description, amount_text))
    if not columns:
        names = ", ".join(SHEETS_COLUMNS)
        raise ImporterError(f"The file '{path}' has no header row with the columns {names}.")
    return rows, problems


def _rate_on(rates: dict[date, Decimal], day: date) -> Decimal | None:
    start = max((start for start in rates if start <= day), default=None)
    return None if start is None else rates[start]


def import_sheets(
    data_root: str | os.PathLike[str],
    csv_file: str | os.PathLike[str],
    *,
    client: str,
    dry_run: bool = False,
    today: date | None = None,
    config: Config | None = None,
) -> SheetsResult:
    """Import the time of `client` that is not billed yet from a Sheets export (spec 10.5).

    A row that is later than the `period_end` of the last imported invoice of
    the client becomes a time entry without an invoice. An older row is only
    compared with the entries: a date on which the hours are different goes in
    the report. `Amount` is compared with hours x rate (`rates.csv`) and is
    never stored. A second run adds nothing. With `dry_run=True` no file changes.
    """
    root = _absolute(data_root)
    cfg = config or load_config(root / INVOICING_DIR / "config.yaml")
    if client not in cfg.clients:
        known = ", ".join(cfg.clients)
        raise ImporterError(f"Unknown client '{client}'. The clients are: {known}.")
    source = _absolute(csv_file)
    rows, problems = read_sheet(source)
    result = SheetsResult(client=client, source=source.name, dry_run=dry_run)
    result.needs_review = problems

    ends = []
    for invoice in store.read_rows(invoicing.invoices_path(root), INVOICES_HEADER):
        if (
            invoice["client"] == client
            and invoice["source"] == "import"
            and invoice["status"] != "void"
        ):
            try:
                ends.append(date.fromisoformat(invoice["period_end"]))
            except ValueError:
                continue
    result.cutoff = max(ends, default=None)

    time_dir = root / INVOICING_DIR / store.TIME_DIR
    old_time: dict[Path, list[dict[str, str]]] = {}
    if time_dir.is_dir():
        for path in sorted(time_dir.iterdir()):
            if path.is_file() and re.fullmatch(r"\d{4}\.csv", path.name):
                old_time[path] = store.read_rows(path, TIME_HEADER)
    new_time = {path: list(entries) for path, entries in old_time.items()}
    used_ids: set[str] = set()
    known_keys: set[tuple[str, ...]] = set()
    entry_hours: dict[date, Decimal] = {}  # the hours of the client for each day
    for entries in old_time.values():
        for entry in entries:
            used_ids.add(entry["id"])
            if entry["client"] != client:
                continue
            try:
                hours = Decimal(entry["hours"])
                day = date.fromisoformat(entry["date"])
            except (InvalidOperation, ValueError):
                continue
            known_keys.add(_entry_key(client, entry["date"], hours, entry["description"]))
            entry_hours[day] = entry_hours.get(day, _ZERO) + hours

    rate_rows = store.read_rows(root / INVOICING_DIR / RATES_FILE, RATES_HEADER)
    rates = _rate_table(rate_rows).get(client, {})
    old_hours: dict[date, Decimal] = {}  # the hours of the old rows for each day
    added: dict[tuple[str, ...], int] = {}
    previous: SheetRow | None = None
    for row in rows:
        day = row.date.isoformat()
        if previous is not None and row.date < previous.date:
            result.notes.append(
                f"Row {row.number} has the date {day}, but it is after row {previous.number} "
                f"that has the date {previous.date.isoformat()}. The row was accepted."
            )
        previous = row

        if row.amount_text:
            amount = _parse_money(row.amount_text)
            rate = _rate_on(rates, row.date)
            if amount is None:
                result.amounts.append(
                    f"Row {row.number} ({day}): the amount '{row.amount_text}' cannot be read."
                )
            elif rate is None:
                result.amounts.append(
                    f"Row {row.number} ({day}): rates.csv has no rate on this date. "
                    "The amount was not compared."
                )
            elif _to_cents(row.hours * rate) != amount:
                result.amounts.append(
                    f"Row {row.number} ({day}): the amount {pdf.format_money(amount)} is not "
                    f"{pdf.format_hours(row.hours)} hours x {pdf.format_money(rate)} = "
                    f"{pdf.format_money(_to_cents(row.hours * rate))}."
                )

        if result.cutoff is not None and row.date <= result.cutoff:
            result.checked += 1
            old_hours[row.date] = old_hours.get(row.date, _ZERO) + row.hours
            continue

        sections, leftover = describe.parse(row.description, cfg.categories)
        description = describe.compose(sections, cfg.categories, leftover)
        if leftover:
            result.notes.append(
                f"Row {row.number} ({day}) has text without a category: '{leftover}'."
            )
        key = _entry_key(client, day, row.hours, description)
        if key in known_keys:
            result.already.append(row.number)
            continue
        if key in added:
            result.notes.append(
                f"Row {row.number} ({day}) is the same as row {added[key]}. No entry was added."
            )
            continue
        added[key] = row.number
        entry = {
            "id": _new_id(used_ids),
            "date": day,
            "client": client,
            "hours": timeentries.format_hours(row.hours),
            "description": description,
            "invoice_id": "",
        }
        new_time.setdefault(time_dir / f"{row.date.year:04d}.csv", []).append(entry)
        result.entries.append(entry)

    for day in sorted(old_hours):
        found = entry_hours.get(day)
        if found is None:
            result.mismatches.append(
                f"{day.isoformat()}: the sheet has {pdf.format_hours(old_hours[day])} hours. "
                "No time entry has this date."
            )
        elif found != old_hours[day]:
            result.mismatches.append(
                f"{day.isoformat()}: the sheet has {pdf.format_hours(old_hours[day])} hours. "
                f"The time entries have {pdf.format_hours(found)} hours."
            )
    if old_hours:
        first, last = min(old_hours), max(old_hours)
        for day in sorted(entry_hours):
            if first <= day <= last and day not in old_hours:
                result.mismatches.append(
                    f"{day.isoformat()}: the time entries have "
                    f"{pdf.format_hours(entry_hours[day])} hours. No sheet row has this date."
                )
        result.mismatches.sort()

    result.report = _sheets_report(result, today or date.today())
    if not dry_run:
        writes = [
            (path, TIME_HEADER, old_time.get(path, []), entries)
            for path, entries in new_time.items()
            if entries != old_time.get(path, [])
        ]
        invoicing._write_with_roll_back(writes, store.atomic_write_csv)
        result.report_path = report_path(root)
        _write_text(result.report_path, result.report)
    return result


def _sheets_report(result: SheetsResult, today: date) -> str:
    """Return the report of a Sheets import as Markdown."""
    mode = "dry run (no file was changed)" if result.dry_run else "import"
    out = [
        "# Import report",
        "",
        f"Date: {today.isoformat()}. Mode: {mode}.",
        f"Source: the Sheets export `{result.source}` for the client {result.client}.",
        "",
    ]
    if result.cutoff is None:
        limit = "The client has no imported invoice. All rows are time that is not billed."
    else:
        limit = (
            f"The last imported invoice ends on {result.cutoff.isoformat()}. "
            "Later rows are time that is not billed."
        )
    out += [limit, ""]

    imported = [
        f"- {row['date']}: {row['hours']} hours. {row['description']}" for row in result.entries
    ]
    if imported:
        imported.append(f"- Time entries: {len(result.entries)}.")
    out += _section("Would import" if result.dry_run else "Imported", imported)

    already = []
    if result.already:
        numbers = ", ".join(str(number) for number in result.already)
        already.append(f"- Rows that are time entries already: {numbers}.")
    out += _section("Already imported", already)

    checked = []
    if result.checked:
        checked.append(f"- Rows on or before the last imported invoice: {result.checked}.")
        checked.extend(f"- Mismatch: {text}" for text in result.mismatches)
        if not result.mismatches:
            checked.append("- The hours of each date agree with the time entries.")
    out += _section("Checked against the invoices", checked)

    out += _section("Amounts", [f"- Mismatch: {text}" for text in result.amounts])
    out += _section("Needs review", [f"- {text}" for text in result.needs_review])
    out += _section("Notes", [f"- {note}" for note in result.notes])
    return "\n".join(out).rstrip("\n") + "\n"
