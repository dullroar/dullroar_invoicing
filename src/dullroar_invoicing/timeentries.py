"""Add, list, edit and remove time entries (spec 5.4 and 8.4).

The entries are in `Invoicing/time/YYYY.csv`. The year of the entry date picks
the file. This module has no CLI code and no GUI code. `store.py` does all
writes. `describe.py` makes the descriptions.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from dullroar_invoicing import describe, store
from dullroar_invoicing.config import Config, load_config
from dullroar_invoicing.ids import new_id
from dullroar_invoicing.model import Category, TimeEntry
from dullroar_invoicing.settings import INVOICING_DIR, TIME_HEADER

_YEAR_FILE = re.compile(r"\d{4}\.csv")
_CENT = Decimal("0.01")


class TimeEntryError(Exception):
    """A problem with a time entry. The message is one line for the user."""


def invoicing_dir(data_root: str | os.PathLike[str]) -> Path:
    """Return the `Invoicing/` folder of the data root."""
    return Path(data_root) / INVOICING_DIR


def _config(data_root: str | os.PathLike[str], config: Config | None) -> Config:
    if config is not None:
        return config
    return load_config(invoicing_dir(data_root) / "config.yaml")


def _year_path(data_root: str | os.PathLike[str], year: int) -> Path:
    return invoicing_dir(data_root) / store.TIME_DIR / f"{year:04d}.csv"


def _year_paths(data_root: str | os.PathLike[str]) -> list[Path]:
    """Return the real year files, in name order. Conflict copies are not in the list."""
    folder = invoicing_dir(data_root) / store.TIME_DIR
    if not folder.is_dir():
        return []
    return sorted(
        path for path in folder.iterdir() if path.is_file() and _YEAR_FILE.fullmatch(path.name)
    )


def format_hours(hours: Decimal) -> str:
    """Return the hours as the file has them: 2 decimal places at most, 1 at least."""
    rounded = hours.quantize(_CENT, rounding=ROUND_HALF_UP)
    text = f"{rounded:f}"
    return text[:-1] if text.endswith("0") else text


def _check_hours(hours: Decimal) -> Decimal:
    if not isinstance(hours, Decimal):
        raise TypeError(f"hours must be a Decimal, not {type(hours).__name__}")
    rounded = hours.quantize(_CENT, rounding=ROUND_HALF_UP) if hours.is_finite() else hours
    if not rounded.is_finite() or rounded <= 0:
        raise TimeEntryError("The hours must be more than zero.")
    if rounded >= 10000:
        raise TimeEntryError("The hours must be less than 10000.")
    return rounded


def _check_client(client: str, config: Config) -> str:
    if client not in config.clients:
        known = ", ".join(config.clients)
        raise TimeEntryError(f"Unknown client '{client}'. The clients are: {known}.")
    return client


def build_description(
    text: str | None,
    sections: Iterable[Sequence[str]] | None,
    categories: Sequence[Category],
) -> str:
    """Return the canonical description.

    `text` is free text. It is parsed, so a singular label becomes plural.
    `sections` is a list of `(category, text)` pairs. The category matches the
    names and the aliases, case-insensitive. The pairs go after the segments
    that the free text has for the same category.
    """
    found, leftover = describe.parse(text or "", categories)
    merged: dict[str, list[str]] = {name: list(segments) for name, segments in found.items()}
    labels: dict[str, str] = {}
    for category in categories:
        for label in (category.name, *category.aliases):
            labels.setdefault(label.strip().lower(), category.name)
    for label, segment in sections or ():
        name = labels.get(label.strip().lower())
        if name is None:
            known = ", ".join(category.name for category in categories)
            raise TimeEntryError(f"Unknown category '{label}'. The categories are: {known}.")
        clean = " ".join(segment.split()).rstrip(". ")
        if clean:
            merged.setdefault(name, []).append(clean)
    return describe.compose(merged, categories, leftover)


def _to_entry(row: dict[str, str], path: Path) -> TimeEntry:
    try:
        return TimeEntry(
            id=row["id"],
            date=date.fromisoformat(row["date"]),
            client=row["client"],
            hours=Decimal(row["hours"]),
            description=row["description"],
            invoice_id=row["invoice_id"] or None,
        )
    except (ValueError, InvalidOperation):
        raise TimeEntryError(
            f"Cannot read {path}: the entry '{row['id']}' has a bad date or bad hours."
        ) from None


def _to_row(entry: TimeEntry) -> dict[str, str]:
    return {
        "id": entry.id,
        "date": entry.date.isoformat(),
        "client": entry.client,
        "hours": format_hours(entry.hours),
        "description": entry.description,
        "invoice_id": entry.invoice_id or "",
    }


def _find(
    data_root: str | os.PathLike[str], entry_id: str
) -> tuple[Path, list[dict[str, str]], int]:
    """Return the file, all its rows and the index of the row that has this id."""
    wanted = entry_id.strip()
    for path in _year_paths(data_root):
        rows = store.read_rows(path, TIME_HEADER)
        for index, row in enumerate(rows):
            if row["id"] == wanted:
                return path, rows, index
    raise TimeEntryError(f"There is no time entry with the id '{entry_id}'.")


def get_entry(data_root: str | os.PathLike[str], entry_id: str) -> TimeEntry:
    """Return the entry that has this id."""
    path, rows, index = _find(data_root, entry_id)
    return _to_entry(rows[index], path)


def _unused_id(data_root: str | os.PathLike[str]) -> str:
    used = {
        row["id"] for path in _year_paths(data_root) for row in store.read_rows(path, TIME_HEADER)
    }
    while True:
        candidate = new_id()
        if candidate not in used:
            return candidate


def add_entry(
    data_root: str | os.PathLike[str],
    client: str,
    day: date,
    hours: Decimal,
    text: str | None = None,
    sections: Iterable[Sequence[str]] | None = None,
    *,
    config: Config | None = None,
) -> TimeEntry:
    """Add an entry to the file of its year. Return the new entry.

    The client key must be in the config. The client can be not active.
    """
    cfg = _config(data_root, config)
    _check_client(client, cfg)
    checked_hours = _check_hours(hours)
    description = build_description(text, sections, cfg.categories)
    entry = TimeEntry(
        id=_unused_id(data_root),
        date=day,
        client=client,
        hours=checked_hours,
        description=description,
    )
    store.append_rows(_year_path(data_root, day.year), TIME_HEADER, [_to_row(entry)])
    return entry


def list_entries(
    data_root: str | os.PathLike[str],
    client: str | None = None,
    *,
    include_billed: bool = False,
    start: date | None = None,
    end: date | None = None,
    config: Config | None = None,
) -> list[TimeEntry]:
    """Return the entries in date order. Billed entries are not in the list by default.

    `start` and `end` are inclusive.
    """
    if client is not None:
        _check_client(client, _config(data_root, config))
    entries: list[TimeEntry] = []
    for path in _year_paths(data_root):
        for row in store.read_rows(path, TIME_HEADER):
            entry = _to_entry(row, path)
            if client is not None and entry.client != client:
                continue
            if entry.invoice_id and not include_billed:
                continue
            if start is not None and entry.date < start:
                continue
            if end is not None and entry.date > end:
                continue
            entries.append(entry)
    entries.sort(key=lambda entry: entry.date)  # A stable sort: the file order stays in one day.
    return entries


def require_unbilled(entry: TimeEntry, action: str) -> None:
    """Raise an error if the entry is billed. `action` is the verb for the message."""
    if entry.invoice_id:
        raise TimeEntryError(
            f"Cannot {action} the entry '{entry.id}': it is billed on the invoice "
            f"'{entry.invoice_id}'."
        )


def edit_entry(
    data_root: str | os.PathLike[str],
    entry_id: str,
    *,
    day: date | None = None,
    hours: Decimal | None = None,
    client: str | None = None,
    text: str | None = None,
    sections: Iterable[Sequence[str]] | None = None,
    config: Config | None = None,
) -> TimeEntry:
    """Change an entry that is not billed. Return the changed entry.

    A value of None keeps the old value. If `text` or `sections` is given, the
    new description is made from them only. It replaces the old description.
    If the new date is in a different year, the row moves to the file of that year.
    """
    path, rows, index = _find(data_root, entry_id)
    old = _to_entry(rows[index], path)
    require_unbilled(old, "edit")
    pairs = list(sections) if sections is not None else []
    description = old.description
    new_client = old.client
    if client is not None or text is not None or pairs:
        cfg = _config(data_root, config)
        if client is not None:
            new_client = _check_client(client, cfg)
        if text is not None or pairs:
            description = build_description(text, pairs, cfg.categories)
    new = TimeEntry(
        id=old.id,
        date=old.date if day is None else day,
        client=new_client,
        hours=old.hours if hours is None else _check_hours(hours),
        description=description,
    )
    target = _year_path(data_root, new.date.year)
    if target == path:
        rows[index] = _to_row(new)
        store.atomic_write_csv(path, TIME_HEADER, rows)
    else:
        # Add the row to the new file first. A failure between the two writes
        # leaves a duplicate id, not a lost entry.
        store.append_rows(target, TIME_HEADER, [_to_row(new)])
        del rows[index]
        store.atomic_write_csv(path, TIME_HEADER, rows)
    return new


def remove_entry(data_root: str | os.PathLike[str], entry_id: str) -> TimeEntry:
    """Remove an entry that is not billed. Return the removed entry."""
    path, rows, index = _find(data_root, entry_id)
    entry = _to_entry(rows[index], path)
    require_unbilled(entry, "remove")
    del rows[index]
    store.atomic_write_csv(path, TIME_HEADER, rows)
    return entry
