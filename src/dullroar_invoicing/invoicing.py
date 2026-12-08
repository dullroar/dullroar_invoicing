"""Build, preview, finalize and void an invoice (spec 7.3, 7.4 and 7.5).

`next_number` and `build_draft` only read. `preview` writes a PDF in the
temporary folder and changes no data. `finalize`, `void`, `mark_sent` and
`mark_paid` change the files of the data root. All money is `Decimal`, rounded
to cents with `ROUND_HALF_UP`. No float is used.
"""

from __future__ import annotations

import dataclasses
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any

import duckdb

from dullroar_invoicing import db, describe, openfile, pdf, store, timeentries
from dullroar_invoicing.config import Config
from dullroar_invoicing.ids import new_id
from dullroar_invoicing.model import Client, Invoice, InvoiceLine
from dullroar_invoicing.settings import INVOICES_HEADER, INVOICING_DIR, TIME_HEADER

CENT = Decimal("0.01")
_ZERO = Decimal("0")

INVOICES_FILE = "invoices.csv"
PREVIEW_DIR = "dullroar_invoicing"
VOID_MARK = " - VOID"

# A function with the parameters `(path, header, rows)` that writes a CSV file.
CsvWriter = Callable[[Any, Any, Any], None]


class InvoiceError(Exception):
    """The invoice cannot be built. The message tells the cause."""


@dataclass(frozen=True)
class Draft(Invoice):
    """An invoice header with its lines and the ids of its time entries.

    The entry ids are in the order of the lines. Finalize puts the invoice id
    on these entries.
    """

    lines: tuple[InvoiceLine, ...] = ()
    entry_ids: tuple[str, ...] = ()


def to_cents(value: Decimal) -> Decimal:
    """Round a money value to cents with `ROUND_HALF_UP`."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _client(config: Config, client: Client | str) -> Client:
    """Return the client of the config. `client` is a key or a `Client`."""
    key = client.key if isinstance(client, Client) else client
    if key not in config.clients:
        known = ", ".join(config.clients)
        raise InvoiceError(f"Unknown client '{key}'. The clients are: {known}.")
    return config.clients[key]


def next_number(con: duckdb.DuckDBPyConnection, config: Config, client: Client | str) -> int:
    """Return the next invoice number of the client.

    The result is the highest number of the client plus 1. If the client has no
    numbered invoice, the result is `number_start`. A void invoice keeps its
    number: the number of a void invoice is never used again.
    """
    found = _client(config, client)
    query = 'SELECT max("number") FROM invoices WHERE client = ?'
    row = con.execute(query, [found.key]).fetchone()
    highest = row[0] if row else None
    if highest is None:
        return found.number_start
    return int(highest) + 1


def number_in_use(con: duckdb.DuckDBPyConnection, client_key: str, number: int) -> bool:
    """Return True if an invoice of the client that is not void has this number."""
    row = con.execute(
        "SELECT count(*) FROM invoices "
        "WHERE client = ? AND \"number\" = ? AND coalesce(status, '') <> 'void'",
        [client_key, number],
    ).fetchone()
    return bool(row and row[0])


def check_number(
    con: duckdb.DuckDBPyConnection, config: Config, client: Client | str, number: int
) -> None:
    """Raise `InvoiceError` if the number override is not permitted for the client."""
    found = _client(config, client)
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise InvoiceError(f"The invoice number must be an integer of 1 or more, not {number!r}.")
    if number_in_use(con, found.key, number):
        raise InvoiceError(
            f"The invoice number {number} already exists for the client '{found.key}'. "
            "Use a different number."
        )


def pdf_path(client: Client, invoice_date: date) -> str:
    """Return the PDF path of the invoice, relative to the data root (spec 7.5)."""
    name = f"{invoice_date.isoformat()} - {client.file_label} Invoice.pdf"
    return f"{client.pdf_folder}/{invoice_date.year:04d}/{name}"


def _unused_invoice_id(con: duckdb.DuckDBPyConnection) -> str:
    used = {row[0] for row in con.execute("SELECT invoice_id FROM invoices").fetchall()}
    while True:
        candidate = new_id()
        if candidate not in used:
            return candidate


def _selected_entries(
    con: duckdb.DuckDBPyConnection, client_key: str, start: date, end: date
) -> list[tuple]:
    """Return `(id, date, hours, description, rate)` of the unbilled entries of the period.

    The order is the date, then the order of the entries in the files.
    """
    # A scan of the view without a join keeps the order of the files.
    ids = con.execute("SELECT id FROM time_entries").fetchall()
    order = {row[0]: index for index, row in enumerate(ids)}
    rows = con.execute(
        'SELECT id, "date", hours, description, hourly_rate FROM priced_entries '
        "WHERE client = ? AND coalesce(invoice_id, '') = '' AND \"date\" BETWEEN ? AND ?",
        [client_key, start, end],
    ).fetchall()
    rows.sort(key=lambda row: (row[1], order.get(row[0], len(order))))
    return rows


def build_draft(
    con: duckdb.DuckDBPyConnection,
    config: Config,
    client: Client | str,
    start: date,
    end: date,
    invoice_date: date,
    number: int | None = None,
) -> Draft:
    """Build the draft invoice of the client for the period `start` to `end`.

    The entries are the unbilled entries of the client in the period (the two
    dates are included). Each date gives one line. `number=None` uses
    `next_number`. A number that a non-void invoice of the client has is an error.
    """
    found = _client(config, client)
    if start > end:
        raise InvoiceError(
            f"The period start {start.isoformat()} is after the period end {end.isoformat()}."
        )
    if number is None:
        number = next_number(con, config, found)
    else:
        check_number(con, config, found, number)

    rows = _selected_entries(con, found.key, start, end)
    if not rows:
        raise InvoiceError(
            f"The client '{found.key}' has no unbilled time entries from "
            f"{start.isoformat()} to {end.isoformat()}."
        )
    no_rate = [f"{row[0]} ({row[1].isoformat()})" for row in rows if row[4] is None]
    if no_rate:
        raise InvoiceError(
            f"These time entries of the client '{found.key}' have no rate: "
            f"{', '.join(no_rate)}. Add a row to rates.csv."
        )

    by_day: dict[date, list[tuple]] = {}
    for row in rows:
        by_day.setdefault(row[1], []).append(row)

    lines = []
    for day, entries in by_day.items():
        hours = sum((Decimal(entry[2]) for entry in entries), _ZERO)
        rate = Decimal(entries[0][4])
        texts = [entry[3] or "" for entry in entries]
        lines.append(
            InvoiceLine(
                date=day,
                hours=hours,
                description=describe.merge(texts, config.categories),
                rate=rate,
                amount=to_cents(hours * rate),
            )
        )

    rates = {line.rate for line in lines}
    return Draft(
        invoice_id=_unused_invoice_id(con),
        client=found.key,
        number=number,
        invoice_date=invoice_date,
        period_start=start,
        period_end=end,
        hours=sum((line.hours for line in lines), _ZERO),
        rate=rates.pop() if len(rates) == 1 else None,
        amount=sum((line.amount for line in lines), _ZERO),
        pdf_path=pdf_path(found, invoice_date),
        lines=tuple(lines),
        entry_ids=tuple(row[0] for row in rows),
    )


# --- The files of the data root ----------------------------------------------


def invoices_path(data_root: str | os.PathLike[str]) -> Path:
    """Return the path of `invoices.csv` in the data root."""
    return Path(data_root) / INVOICING_DIR / INVOICES_FILE


def _year_paths(data_root: str | os.PathLike[str]) -> list[Path]:
    """Return the real year files of the time entries. Conflict copies are not in the list."""
    folder = Path(data_root) / INVOICING_DIR
    return [folder / name for name in db.year_files(folder)]


def _date_or_none(text: str) -> date | None:
    return date.fromisoformat(text) if text else None


def _to_invoice(row: dict[str, str], path: Path) -> Invoice:
    try:
        return Invoice(
            invoice_id=row["invoice_id"],
            client=row["client"],
            number=int(row["number"]) if row["number"] else None,
            invoice_date=date.fromisoformat(row["invoice_date"]),
            period_start=date.fromisoformat(row["period_start"]),
            period_end=date.fromisoformat(row["period_end"]),
            hours=Decimal(row["hours"]),
            rate=Decimal(row["rate"]) if row["rate"] else None,
            amount=Decimal(row["amount"]),
            pdf_path=row["pdf_path"],
            sent_date=_date_or_none(row["sent_date"]),
            paid_date=_date_or_none(row["paid_date"]),
            status=row["status"],
            source=row["source"],
        )
    except (ValueError, InvalidOperation):
        raise InvoiceError(
            f"Cannot read {path}: the invoice '{row['invoice_id']}' has a bad value."
        ) from None


def _to_row(invoice: Invoice) -> dict[str, str]:
    return {
        "invoice_id": invoice.invoice_id,
        "client": invoice.client,
        "number": "" if invoice.number is None else str(invoice.number),
        "invoice_date": invoice.invoice_date.isoformat(),
        "period_start": invoice.period_start.isoformat(),
        "period_end": invoice.period_end.isoformat(),
        "hours": timeentries.format_hours(invoice.hours),
        "rate": "" if invoice.rate is None else f"{to_cents(invoice.rate):f}",
        "amount": f"{to_cents(invoice.amount):f}",
        "pdf_path": invoice.pdf_path,
        "sent_date": invoice.sent_date.isoformat() if invoice.sent_date else "",
        "paid_date": invoice.paid_date.isoformat() if invoice.paid_date else "",
        "status": invoice.status,
        "source": invoice.source,
    }


def _label(row: dict[str, str]) -> str:
    """Return a short name of an invoice row for a message."""
    number = f"number {row['number']}" if row["number"] else "no number"
    return f"'{row['invoice_id']}' ({row['client']}, {number}, {row['invoice_date']})"


def _row_index(rows: list[dict[str, str]], invoice_id: str) -> int:
    for index, row in enumerate(rows):
        if row["invoice_id"] == invoice_id:
            return index
    raise InvoiceError(f"There is no invoice with the id '{invoice_id}'.")


def list_invoices(
    data_root: str | os.PathLike[str], client: str | None = None, *, unpaid: bool = False
) -> list[Invoice]:
    """Return the invoices in the order of the invoice date, then the number.

    `client` keeps only the invoices of that client. `unpaid=True` keeps only
    the invoices that are not void and have no paid date.
    """
    path = invoices_path(data_root)
    found = []
    for row in store.read_rows(path, INVOICES_HEADER):
        invoice = _to_invoice(row, path)
        if client is not None and invoice.client != client:
            continue
        if unpaid and (invoice.status == "void" or invoice.paid_date is not None):
            continue
        found.append(invoice)
    found.sort(key=lambda invoice: (invoice.invoice_date, invoice.number or 0))
    return found


def find_invoice(
    data_root: str | os.PathLike[str], reference: str, client: str | None = None
) -> Invoice:
    """Return the invoice that `reference` names: an invoice id or an invoice number.

    An invoice id is tried first. A number can match the invoices of more than
    one client, and a void invoice keeps its number. So, for a number, the
    invoices that are not void are preferred. If more than one invoice stays,
    the error tells the user to give the client or the invoice id.
    """
    path = invoices_path(data_root)
    wanted = reference.strip()
    rows = store.read_rows(path, INVOICES_HEADER)
    if client is not None:
        rows = [row for row in rows if row["client"] == client]
    of_client = f" for the client '{client}'" if client is not None else ""

    by_id = [row for row in rows if row["invoice_id"] == wanted]
    if by_id:
        return _to_invoice(by_id[0], path)
    if not wanted.isdecimal():
        raise InvoiceError(f"There is no invoice with the id '{reference}'{of_client}.")
    matches = [row for row in rows if row["number"] and int(row["number"]) == int(wanted)]
    if not matches:
        raise InvoiceError(f"There is no invoice with the number {int(wanted)}{of_client}.")
    if len(matches) > 1:
        matches = [row for row in matches if row["status"] != "void"] or matches
    if len(matches) > 1:
        names = ", ".join(_label(row) for row in matches)
        raise InvoiceError(
            f"More than one invoice has the number {int(wanted)}: {names}. "
            "Give --client or the invoice id."
        )
    return _to_invoice(matches[0], path)


def _write_with_roll_back(
    writes: list[tuple[Path, str, list[dict[str, str]], list[dict[str, str]]]],
    writer: CsvWriter,
    undo: Callable[[], None] | None = None,
) -> None:
    """Do the writes `(path, header, old rows, new rows)` in sequence.

    If a write fails, `undo` runs, the files go back to their old rows from the
    copy in memory, and the error is raised again.
    """
    started: list[tuple[Path, str, list[dict[str, str]]]] = []
    try:
        for path, header, old, new in writes:
            started.append((path, header, old))
            writer(path, header, new)
    except BaseException as error:
        not_restored = []
        if undo is not None:
            try:
                undo()
            except OSError:
                not_restored.append("the PDF")
        for path, header, old in started:
            try:
                store.atomic_write_csv(path, header, old)
            except Exception:
                not_restored.append(str(path))
        if not_restored:
            names = ", ".join(not_restored)
            raise InvoiceError(
                f"The write failed ({error}). The roll-back failed for: {names}."
            ) from error
        raise


# --- Preview, finalize, void, sent, paid ---------------------------------------


def preview_path(draft: Draft) -> Path:
    """Return the path of the preview PDF of the draft, in the temporary folder."""
    return Path(tempfile.gettempdir()) / PREVIEW_DIR / PurePosixPath(draft.pdf_path).name


def preview(
    draft: Draft,
    config: Config,
    *,
    open_file: bool = True,
    opener: Callable[[str], object] | None = None,
) -> Path:
    """Write the draft as a PDF with the watermark `DRAFT` and return its path.

    The file goes into the temporary folder. No data changes. With
    `open_file=True`, the viewer of the operating system opens the file.
    Tests give an `opener`, so no program starts.
    """
    found = _client(config, draft.client)
    path = pdf.render(draft, found, config.me, preview_path(draft), draft=True)
    if open_file:
        openfile.open_path(path, opener=opener)
    return path


def finalize(
    data_root: str | os.PathLike[str],
    config: Config,
    draft: Draft,
    *,
    writer: CsvWriter | None = None,
) -> Draft:
    """Write the invoice of the draft to disk: all or nothing (spec 7.5).

    1. The target PDF must not exist. The year folder is made if it is missing.
    2. The PDF is drawn at the target path.
    3. The row is added to `invoices.csv` (`final`, `app`, sent date = invoice date).
    4. The invoice id is put on each time entry of the draft.
    5. If step 3 or 4 fails, the new PDF is deleted, the files go back to their
       old content and the error is raised again.

    All checks are made before step 2. `writer` writes the CSV files. The
    default is `store.atomic_write_csv`. Tests give a writer that fails.
    """
    found = _client(config, draft.client)
    root = Path(data_root)
    target = root / draft.pdf_path
    if target.exists():
        raise InvoiceError(
            f"The file '{draft.pdf_path}' already exists; "
            "void the old invoice or choose another date."
        )

    final = dataclasses.replace(
        draft, sent_date=draft.invoice_date, paid_date=None, status="final", source="app"
    )
    invoices_file = invoices_path(root)
    invoice_rows = store.read_rows(invoices_file, INVOICES_HEADER)
    if any(row["invoice_id"] == draft.invoice_id for row in invoice_rows):
        raise InvoiceError(f"The invoice id '{draft.invoice_id}' already exists. Build again.")
    if draft.number is not None and any(
        row["client"] == found.key
        and row["status"] != "void"
        and row["number"].strip() == str(draft.number)
        for row in invoice_rows
    ):
        raise InvoiceError(
            f"The invoice number {draft.number} already exists for the client '{found.key}'. "
            "Use a different number."
        )
    writes = [(invoices_file, INVOICES_HEADER, invoice_rows, [*invoice_rows, _to_row(final)])]

    wanted = set(draft.entry_ids)
    if not wanted:
        raise InvoiceError("The invoice has no time entries.")
    stamped: set[str] = set()
    for path in _year_paths(root):
        old = store.read_rows(path, TIME_HEADER)
        new = []
        for row in old:
            if row["id"] in wanted:
                if row["invoice_id"] or row["client"] != found.key:
                    raise InvoiceError(
                        f"The time entry '{row['id']}' changed after the draft was built. "
                        "Build the invoice again."
                    )
                stamped.add(row["id"])
                row = {**row, "invoice_id": draft.invoice_id}
            new.append(row)
        if new != old:
            writes.append((path, TIME_HEADER, old, new))
    missing = ", ".join(sorted(wanted - stamped))
    if missing:
        raise InvoiceError(
            f"These time entries do not exist now: {missing}. Build the invoice again."
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    pdf.render(final, found, config.me, target)
    write = store.atomic_write_csv if writer is None else writer
    _write_with_roll_back(writes, write, undo=lambda: target.unlink(missing_ok=True))
    return final


def _void_name(source: Path) -> Path:
    """Return a free name `<stem> - VOID.pdf` beside `source`."""
    candidate = source.with_name(f"{source.stem}{VOID_MARK}{source.suffix}")
    count = 1
    while candidate.exists():
        count += 1
        candidate = source.with_name(f"{source.stem}{VOID_MARK} {count}{source.suffix}")
    return candidate


def void(
    data_root: str | os.PathLike[str],
    invoice_id: str,
    *,
    writer: CsvWriter | None = None,
) -> Invoice:
    """Void an invoice and return it.

    The status becomes `void`. The invoice id is removed from its time entries,
    so the entries can be billed again. The PDF gets the name
    `... Invoice - VOID.pdf`, and `pdf_path` gets the new name. An invoice
    without a PDF file (for example an imported row) only changes in the CSV files.
    If a write fails, the PDF gets its old name and the files go back.
    """
    root = Path(data_root)
    invoices_file = invoices_path(root)
    rows = store.read_rows(invoices_file, INVOICES_HEADER)
    index = _row_index(rows, invoice_id)
    row = rows[index]
    if row["status"] == "void":
        raise InvoiceError(f"The invoice {_label(row)} is void already.")
    changed = {**row, "status": "void"}

    source = root / row["pdf_path"] if row["pdf_path"] else None
    renamed: Path | None = None
    if source is not None and source.is_file():
        renamed = _void_name(source)
        changed["pdf_path"] = PurePosixPath(row["pdf_path"]).with_name(renamed.name).as_posix()

    new_rows = [*rows[:index], changed, *rows[index + 1 :]]
    writes = [(invoices_file, INVOICES_HEADER, rows, new_rows)]
    for path in _year_paths(root):
        old = store.read_rows(path, TIME_HEADER)
        new = [
            {**entry, "invoice_id": ""} if entry["invoice_id"] == invoice_id else entry
            for entry in old
        ]
        if new != old:
            writes.append((path, TIME_HEADER, old, new))

    def name_back() -> None:
        if renamed is not None:
            os.replace(renamed, source)

    if renamed is not None:
        os.replace(source, renamed)
    write = store.atomic_write_csv if writer is None else writer
    _write_with_roll_back(writes, write, name_back)
    return _to_invoice(changed, invoices_file)


def _mark(
    data_root: str | os.PathLike[str],
    invoice_id: str,
    column: str,
    day: date,
    writer: CsvWriter | None,
) -> Invoice:
    invoices_file = invoices_path(data_root)
    rows = store.read_rows(invoices_file, INVOICES_HEADER)
    index = _row_index(rows, invoice_id)
    if rows[index]["status"] == "void":
        raise InvoiceError(f"The invoice {_label(rows[index])} is void. It cannot be marked.")
    changed = {**rows[index], column: day.isoformat()}
    new_rows = [*rows[:index], changed, *rows[index + 1 :]]
    write = store.atomic_write_csv if writer is None else writer
    write(invoices_file, INVOICES_HEADER, new_rows)
    return _to_invoice(changed, invoices_file)


def mark_sent(
    data_root: str | os.PathLike[str],
    invoice_id: str,
    day: date,
    *,
    writer: CsvWriter | None = None,
) -> Invoice:
    """Set the sent date of an invoice to `day`. Return the invoice."""
    return _mark(data_root, invoice_id, "sent_date", day, writer)


def mark_paid(
    data_root: str | os.PathLike[str],
    invoice_id: str,
    day: date,
    *,
    writer: CsvWriter | None = None,
) -> Invoice:
    """Set the paid date of an invoice to `day`. Return the invoice."""
    return _mark(data_root, invoice_id, "paid_date", day, writer)
