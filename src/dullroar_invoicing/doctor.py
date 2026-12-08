"""Health checks of the data and the merge of conflict copies (spec 6.1 and 11.4).

Each check is a function that returns a list of findings. A check only reads.
A check never raises an error for bad data: a file that cannot be read gives
no findings in the checks that need it. `check_headers` reports that file.
`merge_conflicts` is the only function here that changes files.
"""

from __future__ import annotations

import os
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from dullroar_invoicing import store
from dullroar_invoicing.config import Config, load_config
from dullroar_invoicing.settings import (
    INVOICES_HEADER,
    INVOICING_DIR,
    PAY_PERIODS_HEADER,
    RATES_HEADER,
    TIME_HEADER,
)

ERROR = "error"
WARNING = "warning"

CONFIG_FILE = "config.yaml"
RATES_FILE = "rates.csv"
INVOICES_FILE = "invoices.csv"
PAY_PERIODS_FILE = "pay_periods.csv"
PAY_PERIODS_MIN_DAYS = 30

_YEAR_FILE = re.compile(r"\d{4}\.csv")
_MAIN_HEADERS = (
    (RATES_FILE, RATES_HEADER),
    (PAY_PERIODS_FILE, PAY_PERIODS_HEADER),
    (INVOICES_FILE, INVOICES_HEADER),
)


@dataclass(frozen=True)
class Finding:
    """One result of a check. `level` is `error` or `warning`. `text` is one line."""

    level: str
    code: str
    text: str


def _finding(level: str, code: str, text: str) -> Finding:
    return Finding(level=level, code=code, text=" ".join(str(text).split()))


def _base(data_root: str | os.PathLike[str]) -> Path:
    return Path(data_root) / INVOICING_DIR


def _year_paths(data_root: str | os.PathLike[str]) -> list[Path]:
    """Return the real year files, in name order. Conflict copies are not in the list."""
    folder = _base(data_root) / store.TIME_DIR
    if not folder.is_dir():
        return []
    return sorted(
        path for path in folder.iterdir() if path.is_file() and _YEAR_FILE.fullmatch(path.name)
    )


def _rows(path: Path, header: str) -> list[dict[str, str]]:
    """Return the rows of a file. A file that cannot be read gives no rows."""
    try:
        return store.read_rows(path, header)
    except (OSError, store.StoreError):
        return []


def _time_rows(data_root: str | os.PathLike[str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in _year_paths(data_root):
        rows.extend(_rows(path, TIME_HEADER))
    return rows


def _invoice_rows(data_root: str | os.PathLike[str]) -> list[dict[str, str]]:
    return _rows(_base(data_root) / INVOICES_FILE, INVOICES_HEADER)


def _config(data_root: str | os.PathLike[str]) -> Config | None:
    try:
        return load_config(_base(data_root) / CONFIG_FILE)
    except (OSError, ValueError):
        return None


def _entry_label(row: dict[str, str]) -> str:
    return f"'{row['id']}' ({row['date']}, {row['client']})"


def _invoice_label(row: dict[str, str]) -> str:
    number = f"number {row['number']}" if row["number"] else "no number"
    return f"'{row['invoice_id']}' ({row['client']}, {number}, {row['invoice_date']})"


# --- The checks ---------------------------------------------------------------


def check_data_root(data_root: str | os.PathLike[str] | None) -> list[Finding]:
    """The data root and its `Invoicing/` folder must exist."""
    advice = "Run: inv init --data-root PATH"
    if data_root is None or not str(data_root).strip():
        return [_finding(ERROR, "data-root", f"No data root is set. {advice}")]
    root = Path(data_root)
    if not root.is_dir():
        return [_finding(ERROR, "data-root", f"The data root '{root}' is not found.")]
    if not _base(root).is_dir():
        text = f"The data root '{root}' has no {INVOICING_DIR}/ folder. {advice}"
        return [_finding(ERROR, "data-root", text)]
    return []


def check_config(data_root: str | os.PathLike[str]) -> list[Finding]:
    """`config.yaml` must exist and be valid."""
    path = _base(data_root) / CONFIG_FILE
    if not path.is_file():
        return [_finding(ERROR, "config", f"The file '{path}' is missing.")]
    try:
        load_config(path)
    except (OSError, ValueError) as error:
        return [_finding(ERROR, "config", f"{CONFIG_FILE} is not valid: {error}")]
    return []


def lock_held_elsewhere(
    data_root: str | os.PathLike[str],
    *,
    now: datetime | None = None,
    hostname: str | None = None,
    pid: int | None = None,
    pid_alive: Callable[[int], bool] | None = None,
) -> store.LockInfo | None:
    """Return the holder of the lock if a different, recent app instance holds it.

    The lock of this process, the lock of a process of this computer that is
    not alive, and a lock of 12 hours or more do not count. `now`, `hostname`,
    `pid` and `pid_alive` are for tests.
    """
    holder = store.read_lock(_base(data_root))
    if holder is None:
        return None
    host = socket.gethostname() if hostname is None else hostname
    own_pid = os.getpid() if pid is None else pid
    alive = pid_alive or store.pid_is_alive
    if holder.host == host and (holder.pid == own_pid or not alive(holder.pid)):
        return None
    moment = datetime.now(UTC) if now is None else now
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    if moment - holder.started >= store.LOCK_MAX_AGE:
        return None
    return holder


def check_lock(
    data_root: str | os.PathLike[str],
    *,
    now: datetime | None = None,
    hostname: str | None = None,
    pid: int | None = None,
    pid_alive: Callable[[int], bool] | None = None,
) -> list[Finding]:
    """A different app instance must not hold the lock."""
    options = {"now": now, "hostname": hostname, "pid": pid, "pid_alive": pid_alive}
    holder = lock_held_elsewhere(data_root, **options)
    if holder is None:
        return []
    since = holder.started.strftime("%Y-%m-%d %H:%M UTC")
    text = f"Invoicing is open on {holder.host} since {since}."
    return [_finding(WARNING, "lock", text)]


def check_conflict_copies(data_root: str | os.PathLike[str]) -> list[Finding]:
    """A sync tool must not have made a conflict copy of a data file."""
    base = _base(data_root)
    return [
        _finding(
            WARNING,
            "conflict-copy",
            f"'{copy.path.relative_to(base).as_posix()}' is a conflict copy of "
            f"'{copy.main.relative_to(base).as_posix()}'. Run: inv doctor --merge-conflicts",
        )
        for copy in store.find_conflict_copies(base)
    ]


def check_rates(data_root: str | os.PathLike[str]) -> list[Finding]:
    """Each time entry must have a rate.

    The rate is a row of the client in `rates.csv` that starts on or before the
    date of the entry. The dates are ISO text, so the text order is the date order.
    """
    first: dict[str, str] = {}
    for row in _rows(_base(data_root) / RATES_FILE, RATES_HEADER):
        client, start = row["client"], row["effective_from"]
        if client not in first or start < first[client]:
            first[client] = start
    found = []
    for row in _time_rows(data_root):
        start = first.get(row["client"])
        if start is None or row["date"] < start:
            text = f"The time entry {_entry_label(row)} has no rate. Add a row to {RATES_FILE}."
            found.append(_finding(ERROR, "no-rate", text))
    return found


def check_clients(data_root: str | os.PathLike[str]) -> list[Finding]:
    """The client of each time entry must be in `config.yaml`."""
    config = _config(data_root)
    if config is None:
        return []  # `check_config` reports the cause.
    return [
        _finding(
            ERROR,
            "unknown-client",
            f"The time entry {_entry_label(row)} has a client that is not in {CONFIG_FILE}.",
        )
        for row in _time_rows(data_root)
        if row["client"] not in config.clients
    ]


def check_invoice_ids(data_root: str | os.PathLike[str]) -> list[Finding]:
    """The `invoice_id` of each billed entry must be in `invoices.csv`."""
    known = {row["invoice_id"] for row in _invoice_rows(data_root)}
    return [
        _finding(
            ERROR,
            "unknown-invoice",
            f"The time entry {_entry_label(row)} is billed on the invoice "
            f"'{row['invoice_id']}', which is not in {INVOICES_FILE}.",
        )
        for row in _time_rows(data_root)
        if row["invoice_id"] and row["invoice_id"] not in known
    ]


def check_pdf_paths(data_root: str | os.PathLike[str]) -> list[Finding]:
    """The PDF file of each invoice must exist."""
    root = Path(data_root)
    return [
        _finding(
            WARNING,
            "pdf-missing",
            f"The PDF '{row['pdf_path']}' of the invoice {_invoice_label(row)} is missing.",
        )
        for row in _invoice_rows(root)
        if row["pdf_path"] and not (root / row["pdf_path"]).is_file()
    ]


def check_duplicate_numbers(data_root: str | os.PathLike[str]) -> list[Finding]:
    """Two invoices of one client that are not void must not have the same number."""
    groups: dict[tuple[str, str], list[str]] = {}
    for row in _invoice_rows(data_root):
        number = row["number"].strip()
        if number and row["status"] != "void":
            groups.setdefault((row["client"], number), []).append(row["invoice_id"])
    return [
        _finding(
            ERROR,
            "duplicate-number",
            f"The client '{client}' has {len(ids)} invoices with the number {number}: "
            f"{', '.join(ids)}.",
        )
        for (client, number), ids in groups.items()
        if len(ids) > 1
    ]


def check_pay_periods(data_root: str | os.PathLike[str], today: date) -> list[Finding]:
    """`pay_periods.csv` must cover 30 days or more after today.

    The check applies when a client has the cadence `pay_periods`, or when the
    config cannot be read.
    """
    config = _config(data_root)
    if config is not None:
        cadences = {client.cadence for client in config.clients.values()}
        if "pay_periods" not in cadences:
            return []
    path = _base(data_root) / PAY_PERIODS_FILE
    try:
        rows = store.read_rows(path, PAY_PERIODS_HEADER)
    except (OSError, store.StoreError):
        return []  # `check_headers` reports the cause.
    ends = []
    for row in rows:
        try:
            ends.append(date.fromisoformat(row["period_end"]))
        except ValueError:
            continue
    if not ends:
        text = f"{PAY_PERIODS_FILE} has no rows; add the schedule"
        return [_finding(WARNING, "pay-periods", text)]
    last = max(ends)
    if (last - today).days < PAY_PERIODS_MIN_DAYS:
        text = f"{PAY_PERIODS_FILE} ends {last.isoformat()}; add next year's pay schedule"
        return [_finding(WARNING, "pay-periods", text)]
    return []


def check_headers(data_root: str | os.PathLike[str]) -> list[Finding]:
    """Each CSV file must exist and have its correct header."""
    base = _base(data_root)
    files = [(base / name, header) for name, header in _MAIN_HEADERS]
    files.extend((path, TIME_HEADER) for path in _year_paths(data_root))
    found = []
    for path, header in files:
        try:
            store.read_rows(path, header)
        except (OSError, store.StoreError) as error:
            code = "header-mismatch" if "the header is" in str(error) else "file-unreadable"
            found.append(_finding(ERROR, code, str(error)))
    return found


def run_checks(
    data_root: str | os.PathLike[str] | None, today: date, *, quick: bool = False
) -> list[Finding]:
    """Run the checks of spec 11.4 and return all findings.

    If the data root is not found, that is the only finding. `quick=True` runs
    the subset for the GUI start-up: the config, conflict copies, the end of
    `pay_periods.csv` and entries without a rate.
    """
    found = check_data_root(data_root)
    if found:
        return found
    found.extend(check_config(data_root))
    if not quick:
        found.extend(check_lock(data_root))
    found.extend(check_conflict_copies(data_root))
    found.extend(check_rates(data_root))
    if not quick:
        found.extend(check_clients(data_root))
        found.extend(check_invoice_ids(data_root))
        found.extend(check_pdf_paths(data_root))
        found.extend(check_duplicate_numbers(data_root))
    found.extend(check_pay_periods(data_root, today))
    if not quick:
        found.extend(check_headers(data_root))
    return found


def quick_checks(data_root: str | os.PathLike[str] | None, today: date) -> list[Finding]:
    """Run the quick subset of the checks (GUI start-up)."""
    return run_checks(data_root, today, quick=True)


def has_errors(findings: list[Finding]) -> bool:
    """Return True if a finding has the level `error`."""
    return any(finding.level == ERROR for finding in findings)


# --- Merge of conflict copies ---------------------------------------------------


@dataclass(frozen=True)
class MergeResult:
    """The result of the merge of one conflict copy.

    - `added`: the number of rows that went from the copy into the main file.
    - `differences`: one line for each row that is in the two files with
      different values. The main file kept its row.
    - `renamed_to`: the new name of the copy. None if the copy was not merged.
    - `message`: the cause, if the copy was not merged.
    """

    copy: Path
    main: Path
    added: int = 0
    differences: tuple[str, ...] = ()
    renamed_to: Path | None = None
    message: str = ""

    @property
    def merged(self) -> bool:
        return self.renamed_to is not None

    def lines(self) -> list[str]:
        """Return the text of the result, one item in each line."""
        if not self.merged:
            return [f"Not merged: '{self.copy.name}': {self.message}"]
        lines = [
            f"Merged '{self.copy.name}' into '{self.main.name}': rows added: {self.added}, "
            f"rows that differ: {len(self.differences)}."
        ]
        lines.extend(f"  {text}" for text in self.differences)
        lines.append(f"  The copy has the new name '{self.renamed_to.name}'.")
        return lines


def _merge_spec(copy: store.ConflictCopy) -> tuple[str, str] | None:
    """Return `(header, key column)` of the file. Return None if the file has no id column."""
    if copy.main.parent.name == store.TIME_DIR:
        return TIME_HEADER, "id"
    if copy.main.name == INVOICES_FILE:
        return INVOICES_HEADER, "invoice_id"
    return None


def _difference(key: str, main_row: dict[str, str], copy_row: dict[str, str]) -> str:
    parts = [
        f"{column}: main '{main_row[column]}', copy '{copy_row[column]}'"
        for column in main_row
        if main_row[column] != copy_row[column]
    ]
    return f"{key} differs; the main file wins. {'; '.join(parts)}."


def _merged_name(path: Path, today: date) -> Path:
    """Return a free name `<name>.merged-YYYYMMDD` beside `path`."""
    stamp = today.strftime("%Y%m%d")
    candidate = path.with_name(f"{path.name}.merged-{stamp}")
    count = 1
    while candidate.exists():
        count += 1
        candidate = path.with_name(f"{path.name}.merged-{stamp}-{count}")
    return candidate


def _merge_one(
    data_root: str | os.PathLike[str], copy: store.ConflictCopy, today: date
) -> MergeResult:
    spec = _merge_spec(copy)
    if spec is None:
        text = "the file has no id column. Compare it with the main file by hand."
        return MergeResult(copy.path, copy.main, message=text)
    header, key = spec
    try:
        copy_rows = store.read_rows(copy.path, header)
        main_rows = store.read_rows(copy.main, header) if copy.main.exists() else []
        # An edit can move a time entry to the file of a different year. So an
        # id that is in any year file is not a new row.
        known = {row[key]: row for row in main_rows}
        if key == "id":
            for path in _year_paths(data_root):
                if path != copy.main:
                    for row in store.read_rows(path, header):
                        known.setdefault(row[key], row)
    except (OSError, store.StoreError) as error:
        return MergeResult(copy.path, copy.main, message=" ".join(str(error).split()))

    new_rows: list[dict[str, str]] = []
    differences: list[str] = []
    for row in copy_rows:
        current = known.get(row[key])
        if current is None:
            known[row[key]] = row
            new_rows.append(row)
        elif current != row:
            differences.append(_difference(row[key], current, row))
    try:
        if new_rows:
            store.atomic_write_csv(copy.main, header, [*main_rows, *new_rows])
        target = _merged_name(copy.path, today)
        os.replace(copy.path, target)
    except (OSError, store.StoreError) as error:
        return MergeResult(copy.path, copy.main, message=" ".join(str(error).split()))
    return MergeResult(
        copy.path,
        copy.main,
        added=len(new_rows),
        differences=tuple(differences),
        renamed_to=target,
    )


def merge_conflicts(
    data_root: str | os.PathLike[str], today: date | None = None
) -> list[MergeResult]:
    """Merge the conflict copies into their main files (spec 6.1).

    The rows are joined by `id` (time files) or `invoice_id` (`invoices.csv`).
    A row that is only in the copy goes into the main file. When a row is in
    the two files with different values, the main file wins and the result has
    the difference. Then the copy gets the name `*.merged-YYYYMMDD`. No file is
    deleted. A copy of a file without an id column (`config.yaml`, `rates.csv`,
    `pay_periods.csv`) is not merged: the result tells the user to compare it.
    """
    day = today or date.today()
    copies = store.find_conflict_copies(_base(data_root))
    return [_merge_one(data_root, copy, day) for copy in copies]
