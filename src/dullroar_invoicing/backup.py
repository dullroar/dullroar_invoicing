"""Backup of the data files (spec 11.5).

A backup is a zip file in `Invoicing/backups/`. It holds `config.yaml` and
all CSV files of the `Invoicing/` folder. The name is the local time of the
backup: `YYYY-MM-DDTHHMMSS.zip`. Only the newest 20 backups stay.

"Now" is injected in every function, so the results are repeatable.
"""

from __future__ import annotations

import os
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from dullroar_invoicing.settings import INVOICING_DIR

BACKUPS_DIR = "backups"
CONFIG_FILE = "config.yaml"
KEEP = 20

_NAME_FORMAT = "%Y-%m-%dT%H%M%S"
_NAME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{6}\.zip")


class BackupError(Exception):
    """A backup cannot be made."""


def backups_dir(data_root: str | os.PathLike[str]) -> Path:
    """Return the `Invoicing/backups/` folder of the data root."""
    return Path(data_root) / INVOICING_DIR / BACKUPS_DIR


def _local(now: datetime) -> datetime:
    """Return `now` as local time without a time zone."""
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    return now


def _source_files(invoicing: Path) -> list[Path]:
    """Return `config.yaml` and all CSV files. The `backups/` folder is not included."""
    files = []
    config = invoicing / CONFIG_FILE
    if config.is_file():
        files.append(config)
    backups = invoicing / BACKUPS_DIR
    for path in sorted(invoicing.rglob("*")):
        if path.suffix.lower() != ".csv" or not path.is_file():
            continue
        if backups in path.parents:
            continue
        files.append(path)
    return files


def _backup_files(folder: str | os.PathLike[str]) -> list[Path]:
    """Return the backup files of the folder, the oldest first."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    found = [p for p in folder.iterdir() if _NAME.fullmatch(p.name) and p.is_file()]
    return sorted(found, key=lambda p: p.name)


def make_backup(data_root: str | os.PathLike[str], now: datetime, keep: int = KEEP) -> Path:
    """Zip `config.yaml` and all CSV files. Remove old backups. Return the zip path.

    The names in the zip are relative to the `Invoicing/` folder.
    """
    invoicing = Path(data_root) / INVOICING_DIR
    if not invoicing.is_dir():
        raise BackupError(f"The folder '{invoicing}' does not exist. Run `inv init` first.")
    files = _source_files(invoicing)
    if not files:
        raise BackupError(f"The folder '{invoicing}' has no config.yaml and no CSV file.")
    folder = invoicing / BACKUPS_DIR
    folder.mkdir(exist_ok=True)
    target = folder / f"{_local(now).strftime(_NAME_FORMAT)}.zip"
    # Write a temporary file first, so a stopped backup does not look complete.
    temporary = target.with_name(target.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(invoicing).as_posix())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    prune(folder, keep)
    return target


def prune(backups_dir: str | os.PathLike[str], keep: int = KEEP) -> list[Path]:
    """Remove all backups but the newest `keep`. Return the removed paths.

    Only files with a backup name are removed. Other files stay.
    """
    if keep < 1:
        raise ValueError("keep must be 1 or more.")
    files = _backup_files(backups_dir)
    removed = files[: max(0, len(files) - keep)]
    for path in removed:
        path.unlink()
    return removed


def newest_age(backups_dir: str | os.PathLike[str], now: datetime) -> timedelta | None:
    """Return the age of the newest backup. Return None if there is no backup.

    The age comes from the file name, because a sync tool can change the file time.
    """
    files = _backup_files(backups_dir)
    if not files:
        return None
    made = datetime.strptime(files[-1].stem, _NAME_FORMAT)
    return _local(now) - made
