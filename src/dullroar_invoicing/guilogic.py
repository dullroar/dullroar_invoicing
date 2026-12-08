"""The decisions of the GUI (spec 11.2), without Tk.

The parts are the main window, the invoice dialog, the invoices window and
the start-up checks.

`gui.py` shows widgets and calls this module. This module reads the forms,
makes the list rows and the footer text, and calls the logic modules. So all
rules have tests that do not need a display.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path, PurePosixPath
from types import ModuleType

import duckdb

from dullroar_invoicing import (
    db,
    describe,
    doctor,
    invoicing,
    periods,
    settings,
    store,
    timeentries,
)
from dullroar_invoicing.cli import parse_date, parse_hours
from dullroar_invoicing.config import Config, load_config
from dullroar_invoicing.invoicing import Draft, InvoiceError, to_cents
from dullroar_invoicing.model import Category, Invoice, TimeEntry
from dullroar_invoicing.periods import PeriodError

COLUMNS = ("date", "hours", "amount", "description")
HEADINGS = {"date": "Date", "hours": "Hours", "amount": "Amount", "description": "Description"}


class GuiError(Exception):
    """A problem that the GUI shows to the user. The message is one line."""


# The errors that the GUI shows in a message box. `ConfigError` is a `ValueError`.
ERRORS = (
    ValueError,
    OSError,
    GuiError,
    db.DbError,
    settings.SettingsError,
    store.StoreError,
    timeentries.TimeEntryError,
    InvoiceError,
    PeriodError,
)


@dataclass(frozen=True)
class EntryRow:
    """One row of the list. `amount` is None if the entry has no rate."""

    id: str
    date: date
    hours: Decimal
    amount: Decimal | None
    description: str

    def values(self) -> tuple[str, str, str, str]:
        """Return the texts of the row, in the order of `COLUMNS`."""
        return (
            self.date.isoformat(),
            timeentries.format_hours(self.hours),
            "" if self.amount is None else format_money(self.amount),
            self.description,
        )


@dataclass(frozen=True)
class EditForm:
    """The values that the edit dialog shows for one entry."""

    id: str
    client: str
    date: str
    hours: str
    boxes: dict[str, str]
    leftover: str


def message(error: BaseException) -> str:
    """Return the error as one line for a message box."""
    text = " ".join(str(error).split())
    return text or type(error).__name__


def format_money(amount: Decimal) -> str:
    """Return the amount as `$1,187.50`."""
    return f"${to_cents(amount):,.2f}"


def load(data_root: str | os.PathLike[str]) -> Config:
    """Return the config of the data root."""
    return load_config(timeentries.invoicing_dir(data_root) / "config.yaml")


def active_clients(config: Config) -> list[str]:
    """Return the keys of the active clients, in config order."""
    return [key for key, client in config.clients.items() if client.active]


def start_client(config: Config, last: str | None) -> str:
    """Return the client that the window shows first: the last one, if it is active."""
    clients = active_clients(config)
    if not clients:
        raise GuiError("The config has no active client. Edit config.yaml.")
    return last if last in clients else clients[0]


def step_date(text: str, days: int, today: date) -> str | None:
    """Return the date of the Date box, moved by `days`. This is for the `+` and `-` keys.

    Return None if the box does not have a full, valid date. Then the key is
    a normal character, so the user can type `2026-11-24` or `-3`.
    """
    try:
        start = parse_date(text, today)
    except ValueError:
        return None
    try:
        return (start + timedelta(days=days)).isoformat()
    except OverflowError:
        return start.isoformat()


def entry_rows(data_root: str | os.PathLike[str], client: str, today: date) -> list[EntryRow]:
    """Return the list rows: the unbilled entries of the client, in date order.

    The amount is the hours times the rate on the entry date (spec 7.1).
    """
    entries = timeentries.list_entries(data_root, client)
    con = db.connect(data_root, today)
    try:
        found = con.execute(
            "SELECT id, hourly_rate FROM priced_entries WHERE client = ?", [client]
        ).fetchall()
    except duckdb.Error as error:
        raise GuiError(f"Cannot read the rates: {message(error)}") from None
    finally:
        con.close()
    rates = dict(found)
    rows = []
    for entry in entries:
        rate = rates.get(entry.id)
        amount = None if rate is None else to_cents(entry.hours * rate)
        rows.append(EntryRow(entry.id, entry.date, entry.hours, amount, entry.description))
    return rows


def footer_text(rows: Sequence[EntryRow]) -> str:
    """Return the footer of the list, for example `Unbilled: 12.5 h · $1,187.50`."""
    hours = sum((row.hours for row in rows), Decimal("0"))
    amount = sum((row.amount for row in rows if row.amount is not None), Decimal("0"))
    text = f"Unbilled: {timeentries.format_hours(hours)} h · {format_money(amount)}"
    missing = sum(1 for row in rows if row.amount is None)
    if missing:
        text += f" ({missing} without a rate)"
    return text


def build_description(
    boxes: Mapping[str, str], categories: Sequence[Category], leftover: str = ""
) -> str:
    """Return the canonical description from the category boxes (spec 8.4).

    `boxes` maps each category name to the text of its box. `leftover` is text
    that has no category. It goes first.
    """
    names = {category.name for category in categories}
    for name in boxes:
        if name not in names:
            raise GuiError(f"Unknown category '{name}'.")
    sections = {name: [text.strip().rstrip(". ")] for name, text in boxes.items()}
    return describe.compose(sections, categories, leftover)


def fill_boxes(description: str, categories: Sequence[Category]) -> tuple[dict[str, str], str]:
    """Return `(boxes, leftover)` for a description (spec 8.4).

    `boxes` has one text for each category, in config order. An empty text
    means that the description has no section for the category.
    """
    sections, leftover = describe.parse(description, categories)
    boxes = {c.name: describe.JOINER.join(sections.get(c.name, ())) for c in categories}
    return boxes, leftover


def add_entry(
    data_root: str | os.PathLike[str],
    config: Config,
    client: str,
    date_text: str,
    hours_text: str,
    boxes: Mapping[str, str],
    today: date,
) -> TimeEntry:
    """Add the entry of the top bar and the category boxes. Return the new entry."""
    day = parse_date(date_text, today)
    hours = _hours(hours_text)
    description = build_description(boxes, config.categories)
    return timeentries.add_entry(data_root, client, day, hours, description, config=config)


def edit_form(data_root: str | os.PathLike[str], entry_id: str, config: Config) -> EditForm:
    """Return the values for the edit dialog of one entry."""
    entry = timeentries.get_entry(data_root, entry_id)
    timeentries.require_unbilled(entry, "edit")
    boxes, leftover = fill_boxes(entry.description, config.categories)
    return EditForm(
        id=entry.id,
        client=entry.client,
        date=entry.date.isoformat(),
        hours=timeentries.format_hours(entry.hours),
        boxes=boxes,
        leftover=leftover,
    )


def edit_clients(config: Config, form: EditForm) -> list[str]:
    """Return the clients for the edit dialog: the active ones and the one of the entry."""
    clients = active_clients(config)
    return clients if form.client in clients else [form.client, *clients]


def save_entry(
    data_root: str | os.PathLike[str],
    config: Config,
    form: EditForm,
    client: str,
    date_text: str,
    hours_text: str,
    boxes: Mapping[str, str],
    today: date,
) -> TimeEntry:
    """Save the edit dialog. Return the changed entry.

    Text of the old description that has no category stays in the description.
    """
    day = parse_date(date_text, today)
    hours = _hours(hours_text)
    description = build_description(boxes, config.categories, form.leftover)
    return timeentries.edit_entry(
        data_root, form.id, day=day, hours=hours, client=client, text=description, config=config
    )


def delete_question(row: EntryRow) -> str:
    """Return the question that the window asks before it removes an entry."""
    date_text, hours, _amount, description = row.values()
    text = f"Remove the entry of {date_text} ({hours} h)?"
    return f"{text}\n\n{description}" if description else text


def delete_entry(data_root: str | os.PathLike[str], entry_id: str) -> TimeEntry:
    """Remove an entry that is not billed. Return the removed entry."""
    return timeentries.remove_entry(data_root, entry_id)


def pdf_folder(data_root: str | os.PathLike[str], config: Config, client: str) -> Path:
    """Return the PDF folder of the client. It must exist."""
    if client not in config.clients:
        raise GuiError(f"Unknown client '{client}'.")
    folder = Path(data_root) / config.clients[client].pdf_folder
    if not folder.is_dir():
        raise GuiError(f"The folder {folder} does not exist. It is made with the first invoice.")
    return folder


# --- The invoice dialog --------------------------------------------------------


@dataclass(frozen=True)
class InvoiceForm:
    """The values that the invoice dialog shows first. All values are texts.

    `expected_pay_date` is empty if the client does not have the `pay_periods` cadence.
    """

    client: str
    start: str
    end: str
    number: str
    date: str
    expected_pay_date: str = ""


def _connect(data_root: str | os.PathLike[str], today: date) -> duckdb.DuckDBPyConnection:
    try:
        return db.connect(data_root, today)
    except duckdb.Error as error:
        raise GuiError(f"Cannot read the data: {message(error)}") from None


def invoice_defaults(
    data_root: str | os.PathLike[str], config: Config, client: str, today: date
) -> InvoiceForm:
    """Return the first values of the invoice dialog (spec 7.2 and 7.3).

    The period and the expected pay date come from `periods.py`. The number is
    the next number of the client. The invoice date is `today`.
    """
    if client not in config.clients:
        raise GuiError(f"Unknown client '{client}'.")
    found = config.clients[client]
    unbilled = [entry.date for entry in timeentries.list_entries(data_root, client)]
    pay_periods = periods.load_pay_periods(data_root) if found.cadence == "pay_periods" else ()
    proposal = periods.propose_period(found, unbilled, today, pay_periods)
    con = _connect(data_root, today)
    try:
        number = invoicing.next_number(con, config, found)
    except duckdb.Error as error:
        raise GuiError(f"Cannot read the invoices: {message(error)}") from None
    finally:
        con.close()
    pay_date = proposal.expected_pay_date
    return InvoiceForm(
        client=client,
        start=proposal.start.isoformat(),
        end=proposal.end.isoformat(),
        number=str(number),
        date=today.isoformat(),
        expected_pay_date="" if pay_date is None else pay_date.isoformat(),
    )


def _number(text: str) -> int | None:
    """Return the invoice number of the Number box. An empty box gives the next number."""
    value = text.strip()
    if not value:
        return None
    if not value.isascii() or not value.isdigit():
        raise ValueError(f"Not a valid invoice number: '{text}'. Use an integer.")
    return int(value)


def build_invoice(
    data_root: str | os.PathLike[str],
    config: Config,
    client: str,
    start_text: str,
    end_text: str,
    number_text: str,
    date_text: str,
    today: date,
) -> Draft:
    """Return the draft invoice for the values of the invoice dialog. No data changes."""
    start = parse_date(start_text, today)
    end = parse_date(end_text, today)
    invoice_date = parse_date(date_text, today)
    number = _number(number_text)
    con = _connect(data_root, today)
    try:
        return invoicing.build_draft(con, config, client, start, end, invoice_date, number)
    except duckdb.Error as error:
        raise GuiError(f"Cannot build the invoice: {message(error)}") from None
    finally:
        con.close()


def line_rows(draft: Draft) -> list[tuple[str, str, str, str]]:
    """Return the texts of the lines of the draft, in the order of `COLUMNS`."""
    return [
        (
            line.date.isoformat(),
            timeentries.format_hours(line.hours),
            format_money(line.amount),
            line.description,
        )
        for line in draft.lines
    ]


def summary_text(draft: Draft) -> str:
    """Return the summary of the draft, for example `Lines: 3 · Hours: 9.0 · Amount: $810.00`."""
    hours = timeentries.format_hours(draft.hours)
    return f"Lines: {len(draft.lines)} · Hours: {hours} · Amount: {format_money(draft.amount)}"


def preview_invoice(
    config: Config, draft: Draft, *, opener: Callable[[str], object] | None = None
) -> Path:
    """Write the preview PDF of the draft and open it. Return its path. No data changes."""
    return invoicing.preview(draft, config, opener=opener)


def finalize_invoice(data_root: str | os.PathLike[str], config: Config, draft: Draft) -> Draft:
    """Finalize the draft (spec 7.5). Return the final invoice."""
    return invoicing.finalize(data_root, config, draft)


def saved_text(invoice: Invoice) -> str:
    """Return the message after Finalize: `Saved <file name>`."""
    return f"Saved {PurePosixPath(invoice.pdf_path).name}"


def invoice_pdf(data_root: str | os.PathLike[str], invoice: Invoice | InvoiceRow) -> Path:
    """Return the PDF file of the invoice. It must exist."""
    if not invoice.pdf_path:
        raise GuiError("The invoice has no PDF file.")
    path = Path(data_root) / invoice.pdf_path
    if not path.is_file():
        raise GuiError(f"The file {path} does not exist.")
    return path


# --- The invoices window -------------------------------------------------------

ALL_CLIENTS = "All"
INVOICE_COLUMNS = (
    "client",
    "number",
    "date",
    "period",
    "hours",
    "amount",
    "sent",
    "paid",
    "status",
)
INVOICE_HEADINGS = {
    "client": "Client",
    "number": "Number",
    "date": "Date",
    "period": "Period",
    "hours": "Hours",
    "amount": "Amount",
    "sent": "Sent",
    "paid": "Paid",
    "status": "Status",
}


@dataclass(frozen=True)
class InvoiceRow:
    """One row of the invoices window."""

    id: str
    client: str
    number: int | None
    date: date
    period_start: date
    period_end: date
    hours: Decimal
    amount: Decimal
    sent_date: date | None
    paid_date: date | None
    status: str
    pdf_path: str

    def values(self) -> tuple[str, ...]:
        """Return the texts of the row, in the order of `INVOICE_COLUMNS`."""
        return (
            self.client,
            "" if self.number is None else str(self.number),
            self.date.isoformat(),
            f"{self.period_start.isoformat()} to {self.period_end.isoformat()}",
            timeentries.format_hours(self.hours),
            format_money(self.amount),
            self.sent_date.isoformat() if self.sent_date else "",
            self.paid_date.isoformat() if self.paid_date else "",
            self.status,
        )

    def label(self) -> str:
        """Return a short name of the invoice for a question."""
        number = "no number" if self.number is None else f"number {self.number}"
        return f"{self.client}, {number}, {self.date.isoformat()}"


def filter_clients(config: Config) -> list[str]:
    """Return the values of the client filter: `All`, then all clients in config order."""
    return [ALL_CLIENTS, *config.clients]


def invoice_rows(
    data_root: str | os.PathLike[str], client: str = ALL_CLIENTS, *, unpaid_only: bool = False
) -> list[InvoiceRow]:
    """Return the rows of the invoices window, in the order of the invoice date.

    `client` is a client key, or `All`. `unpaid_only=True` keeps only the
    invoices that are not void and have no paid date.
    """
    key = None if client in ("", ALL_CLIENTS) else client
    return [
        InvoiceRow(
            id=invoice.invoice_id,
            client=invoice.client,
            number=invoice.number,
            date=invoice.invoice_date,
            period_start=invoice.period_start,
            period_end=invoice.period_end,
            hours=invoice.hours,
            amount=invoice.amount,
            sent_date=invoice.sent_date,
            paid_date=invoice.paid_date,
            status=invoice.status,
            pdf_path=invoice.pdf_path,
        )
        for invoice in invoicing.list_invoices(data_root, key, unpaid=unpaid_only)
    ]


def mark_invoice_sent(data_root: str | os.PathLike[str], invoice_id: str, today: date) -> Invoice:
    """Set the sent date of the invoice to `today`. Return the invoice."""
    return invoicing.mark_sent(data_root, invoice_id, today)


def mark_invoice_paid(data_root: str | os.PathLike[str], invoice_id: str, today: date) -> Invoice:
    """Set the paid date of the invoice to `today`. Return the invoice."""
    return invoicing.mark_paid(data_root, invoice_id, today)


def void_question(row: InvoiceRow) -> str:
    """Return the question that the window asks before it voids an invoice."""
    return (
        f"Void the invoice ({row.label()})?\n\n"
        "Its time entries become unbilled. The PDF gets the name '... - VOID.pdf'."
    )


def void_invoice(data_root: str | os.PathLike[str], invoice_id: str) -> Invoice:
    """Void the invoice (spec 7.5). Return the invoice."""
    return invoicing.void(data_root, invoice_id)


# --- Start-up ------------------------------------------------------------------

BACKUP_MAX_AGE = timedelta(days=7)
BACKUPS_DIR = "backups"
LOCK_QUESTION = "Continue anyway?"
FIRST_RUN_TEXT = (
    "Select the data folder. This is the synced folder that contains, or will contain, "
    "the Invoicing folder."
)


@dataclass(frozen=True)
class StartupPlan:
    """The result of the start-up checks (spec 11.2). The GUI acts on it.

    - `data_root`: the data root. None if no data root is set or it is not found.
    - `lock`: the result of the lock. None if there is no data root.
    - `findings`: the findings of the quick doctor checks. If there is no data
      root, the one finding gives the cause.
    - `backup_due`: the newest backup is older than 7 days, or there is none.
    """

    data_root: Path | None
    lock: store.LockResult | None = None
    findings: tuple[doctor.Finding, ...] = ()
    backup_due: bool = False

    @property
    def needs_data_root(self) -> bool:
        """Return True if the GUI must show the first-run folder picker."""
        return self.data_root is None

    @property
    def lock_question(self) -> str:
        """Return the question of the lock warning dialog. Empty if this process has the lock."""
        if self.lock is None or self.lock.acquired:
            return ""
        return f"{self.lock.warning} {LOCK_QUESTION}"

    @property
    def banner(self) -> str:
        """Return the text of the yellow banner: one line for each finding. Empty if none."""
        if self.data_root is None:
            return ""
        return "\n".join(finding.text for finding in self.findings)


def saved_data_root(saved: Mapping[str, object]) -> Path | None:
    """Return the data root: the environment variable first, then the settings content."""
    from_env = os.environ.get(settings.ENV_DATA_ROOT, "").strip()
    if from_env:
        return Path(from_env).expanduser()
    from_file = saved.get("data_root")
    if isinstance(from_file, str) and from_file.strip():
        return Path(from_file.strip()).expanduser()
    return None


def _backup_module() -> ModuleType | None:
    """Return `backup.py`. Return None if this version of the app does not have it."""
    try:
        return importlib.import_module("dullroar_invoicing.backup")
    except ImportError:
        return None


def backup_due(data_root: str | os.PathLike[str], now: datetime) -> bool:
    """Return True if the newest backup is older than 7 days, or there is no backup.

    Return False if the app has no backup module.
    """
    module = _backup_module()
    if module is None:
        return False
    age = module.newest_age(timeentries.invoicing_dir(data_root) / BACKUPS_DIR, now)
    return age is None or age > BACKUP_MAX_AGE


def run_backup(data_root: str | os.PathLike[str], now: datetime) -> Path | None:
    """Make a backup. Return its path. Return None if the app has no backup module."""
    module = _backup_module()
    if module is None:
        return None
    return module.make_backup(data_root, now)


def _lock_options(
    hostname: str | None,
    pid: int | None,
    pid_alive: Callable[[int], bool] | None,
    release_at_exit: bool,
) -> dict[str, object]:
    return {
        "hostname": None if hostname is None else (lambda: hostname),
        "pid": pid,
        "pid_alive": pid_alive,
        "release_at_exit": release_at_exit,
    }


def startup(
    saved: Mapping[str, object],
    now: datetime,
    *,
    data_root: str | os.PathLike[str] | None = None,
    hostname: str | None = None,
    pid: int | None = None,
    pid_alive: Callable[[int], bool] | None = None,
    release_at_exit: bool = False,
) -> StartupPlan:
    """Do the start-up checks and return the plan for the GUI (spec 11.2).

    `saved` is the content of `settings.yaml`. `now` is the local time. Its
    date is "today" for the checks. `data_root` replaces the data root of the
    environment and of `saved`.

    The steps: find the data root, take the lock (spec 6.1), run the quick
    doctor checks, and find out if a backup is due. The function does not take
    a lock that a different app instance holds. Then `lock_question` of the
    plan is not empty. `hostname`, `pid` and `pid_alive` are for tests.
    """
    root = Path(data_root) if data_root is not None else saved_data_root(saved)
    missing = doctor.check_data_root(root)
    if missing:
        return StartupPlan(data_root=None, findings=tuple(missing))
    moment = now if now.tzinfo is not None else now.astimezone()
    lock = store.acquire_lock(
        timeentries.invoicing_dir(root),
        now=lambda: moment,
        **_lock_options(hostname, pid, pid_alive, release_at_exit),
    )
    findings = doctor.quick_checks(root, now.date())
    return StartupPlan(
        data_root=root,
        lock=lock,
        findings=tuple(findings),
        backup_due=backup_due(root, now),
    )


def force_lock(
    data_root: str | os.PathLike[str],
    now: datetime,
    *,
    hostname: str | None = None,
    pid: int | None = None,
    release_at_exit: bool = False,
) -> store.LockResult:
    """Take the lock of a different app instance. Call this after the user said "Continue"."""
    moment = now if now.tzinfo is not None else now.astimezone()
    return store.acquire_lock(
        timeentries.invoicing_dir(data_root),
        force=True,
        now=lambda: moment,
        **_lock_options(hostname, pid, None, release_at_exit),
    )


def choose_data_root(folder: str | os.PathLike[str], today: date) -> Path:
    """Record the folder of the first-run picker in `settings.yaml`. Return the data root.

    If the folder has no `Invoicing/` folder, make the skeleton, as `inv init` does.
    """
    if not str(folder).strip():
        raise GuiError("Select a folder first.")
    if not Path(folder).expanduser().is_dir():
        raise GuiError(f"The folder '{folder}' is not found.")
    settings.write_settings(folder)
    root = Path(settings.read_settings()["data_root"])
    if not timeentries.invoicing_dir(root).is_dir():
        settings.init_skeleton(root, today)
    return root


def _hours(text: str) -> Decimal:
    if not text.strip():
        raise GuiError("Type the hours first.")
    return parse_hours(text)
