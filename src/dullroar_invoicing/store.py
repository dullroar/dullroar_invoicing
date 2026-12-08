"""The safe file layer (spec 5 and 6.1).

Everything that changes a CSV file goes through this module. It has atomic
writes, the `.lock` file of the running app, and the search for conflict copies
that a sync tool made.
"""

from __future__ import annotations

import atexit
import csv
import os
import re
import socket
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

LOCK_FILE = ".lock"
LOCK_MAX_AGE = timedelta(hours=12)
REPLACE_RETRIES = 5
REPLACE_SLEEP_SECONDS = 0.2
TIME_DIR = "time"
MAIN_STEMS = ("config", "invoices", "pay_periods", "rates")
MAIN_SUFFIXES = (".csv", ".yaml")

_YEAR_STEM = re.compile(r"\d{4}")
_GOOGLE_TAIL = re.compile(r" \(\d+\)")
_ONEDRIVE_TAIL = re.compile(r"-\S.*")


class StoreError(Exception):
    """A storage problem. The message is one line for the user. It names the file."""


def _fields(header: str | Sequence[str]) -> list[str]:
    """Return the column names. The header is a list, or one line with commas."""
    if isinstance(header, str):
        return header.split(",")
    return list(header)


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def atomic_write_csv(
    path: str | os.PathLike[str],
    header: str | Sequence[str],
    rows: Iterable[Mapping[str, Any]],
    *,
    replace: Callable[[Any, Any], None] | None = None,
    sleep: Callable[[Any], None] | None = None,
) -> None:
    """Write a CSV file. The old file stays complete if the write fails.

    The function writes a `.tmp` file in the same folder. Then it puts the
    `.tmp` file in the place of the old file in one operation. A sync tool can
    hold the old file for a short time (`PermissionError`). Then the function
    tries the operation again, up to 5 more times, with 200 ms between.
    Tests pass `replace` and `sleep` to simulate that condition.
    """
    target = Path(path)
    fields = _fields(header)
    do_replace = os.replace if replace is None else replace
    do_sleep = time.sleep if sleep is None else sleep
    tmp = target.with_suffix(".tmp")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n", restval="")
            writer.writeheader()
            for row in rows:
                unknown = [key for key in row if key not in fields]
                if unknown:
                    names = ", ".join(str(key) for key in unknown)
                    raise StoreError(f"Cannot write {target}: unknown column: {names}.")
                writer.writerow({key: "" if value is None else value for key, value in row.items()})
            handle.flush()
            os.fsync(handle.fileno())
        failures = 0
        while True:
            try:
                do_replace(tmp, target)
                return
            except PermissionError:
                failures += 1
                if failures > REPLACE_RETRIES:
                    raise StoreError(
                        f"Cannot write {target}: another program holds the file. "
                        "Wait for the sync to finish, then try again."
                    ) from None
                do_sleep(REPLACE_SLEEP_SECONDS)
    except BaseException:
        _remove_quietly(tmp)
        raise


def read_rows(path: str | os.PathLike[str], header: str | Sequence[str]) -> list[dict[str, str]]:
    """Return the rows of a CSV file. `header` is the header that the file must have."""
    source = Path(path)
    fields = _fields(header)
    try:
        # "utf-8-sig" also reads a file to which a spreadsheet program added a BOM.
        with source.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            found = list(reader.fieldnames or [])
            if found != fields:
                raise StoreError(
                    f"Cannot read {source}: the header is '{','.join(found)}'. "
                    f"It must be '{','.join(fields)}'."
                )
            rows: list[dict[str, str]] = []
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise StoreError(
                        f"Cannot read {source}: line {reader.line_num} does not have "
                        f"{len(fields)} columns."
                    )
                rows.append(row)
            return rows
    except FileNotFoundError:
        raise StoreError(f"Cannot read {source}: the file does not exist.") from None
    except (UnicodeDecodeError, csv.Error) as error:
        raise StoreError(f"Cannot read {source}: {error}.") from None


def append_rows(
    path: str | os.PathLike[str],
    header: str | Sequence[str],
    rows: Iterable[Mapping[str, Any]],
    *,
    replace: Callable[[Any, Any], None] | None = None,
    sleep: Callable[[Any], None] | None = None,
) -> None:
    """Add rows at the end of a CSV file. Create the file with the header if it is absent.

    The files are small. So the function reads all rows and writes the full file
    again with `atomic_write_csv`.
    """
    target = Path(path)
    current: list[Mapping[str, Any]] = []
    if target.exists():
        current.extend(read_rows(target, header))
    current.extend(rows)
    atomic_write_csv(target, header, current, replace=replace, sleep=sleep)


# --- Lock -------------------------------------------------------------------


@dataclass(frozen=True)
class LockInfo:
    """The content of a `.lock` file."""

    host: str
    pid: int
    started: datetime


@dataclass(frozen=True)
class LockResult:
    """The result of `acquire_lock`.

    - `acquired`: this process has the lock now.
    - `took_over`: the function replaced the lock of a different holder.
    - `holder`: the different holder (the current one, or the one that was replaced).
    - `warning`: a text for the user when a different, recent holder has the lock.
    """

    acquired: bool
    took_over: bool = False
    holder: LockInfo | None = None
    warning: str = ""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _aware(moment: datetime) -> datetime:
    """Return the moment with a time zone. A moment without a zone is UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def pid_is_alive(pid: int) -> bool:
    """Return True if a process with this pid runs on this computer."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # `os.kill` stops the process on Windows. So ask the system in a different way.
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5  # ERROR_ACCESS_DENIED: the process exists
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def lock_path(invoicing_dir: str | os.PathLike[str]) -> Path:
    """Return the path of the lock file in the `Invoicing/` folder."""
    return Path(invoicing_dir) / LOCK_FILE


def read_lock(invoicing_dir: str | os.PathLike[str]) -> LockInfo | None:
    """Return the content of the lock file. Return None if there is no good lock file."""
    try:
        with lock_path(invoicing_dir).open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    host, pid, started = data.get("host"), data.get("pid"), data.get("started")
    if isinstance(started, str):
        try:
            started = datetime.fromisoformat(started)
        except ValueError:
            return None
    if (
        not isinstance(host, str)
        or not isinstance(pid, int)
        or isinstance(pid, bool)
        or not isinstance(started, datetime)
    ):
        return None
    return LockInfo(host=host, pid=pid, started=_aware(started))


def _write_lock(invoicing_dir: str | os.PathLike[str], info: LockInfo) -> None:
    path = lock_path(invoicing_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"host": info.host, "pid": info.pid, "started": info.started.isoformat()}
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        yaml.safe_dump(data, handle, default_flow_style=False, allow_unicode=True)


def acquire_lock(
    invoicing_dir: str | os.PathLike[str],
    *,
    force: bool = False,
    now: Callable[[], datetime] | None = None,
    hostname: Callable[[], str] | None = None,
    pid: int | None = None,
    pid_alive: Callable[[int], bool] | None = None,
    release_at_exit: bool = False,
) -> LockResult:
    """Take the lock of the `Invoicing/` folder for this process.

    The rules (spec 6.1):

    - No lock file, or a lock file that cannot be read: create the lock.
    - The lock is of this host and its pid is not alive: take it over.
    - Any other lock that is less than 12 hours old: do not take it. The result
      has a warning. The caller asks the user, then calls again with `force=True`.
    - Any other lock that is 12 hours old or more: take it over.

    `now`, `hostname`, `pid` and `pid_alive` are for tests. With
    `release_at_exit=True`, the lock is removed when the program ends normally.
    """
    moment = _aware((now or _utc_now)())
    host = (hostname or socket.gethostname)()
    own_pid = os.getpid() if pid is None else pid
    alive = pid_alive or pid_is_alive
    mine = LockInfo(host=host, pid=own_pid, started=moment)

    holder = read_lock(invoicing_dir)
    if holder is not None and holder.host == host and holder.pid == own_pid:
        return LockResult(acquired=True)  # This process has the lock already.

    took_over = False
    if holder is not None and lock_path(invoicing_dir).exists():
        dead = holder.host == host and not alive(holder.pid)
        recent = moment - holder.started < LOCK_MAX_AGE
        if not dead and recent and not force:
            since = holder.started.strftime("%Y-%m-%d %H:%M UTC")
            warning = (
                f"Invoicing is open on {holder.host} since {since}. Edits on two laptops "
                "at once can create OneDrive conflict copies."
            )
            return LockResult(acquired=False, holder=holder, warning=warning)
        took_over = True

    _write_lock(invoicing_dir, mine)
    if release_at_exit:
        atexit.register(release_lock, invoicing_dir, hostname=lambda: host, pid=own_pid)
    return LockResult(acquired=True, took_over=took_over, holder=holder if took_over else None)


def release_lock(
    invoicing_dir: str | os.PathLike[str],
    *,
    hostname: Callable[[], str] | None = None,
    pid: int | None = None,
) -> bool:
    """Remove the lock file if this process holds it. Return True if it was removed."""
    host = (hostname or socket.gethostname)()
    own_pid = os.getpid() if pid is None else pid
    holder = read_lock(invoicing_dir)
    if holder is None or holder.host != host or holder.pid != own_pid:
        return False
    try:
        lock_path(invoicing_dir).unlink()
    except OSError:
        return False
    return True


# --- Conflict copies --------------------------------------------------------


@dataclass(frozen=True)
class ConflictCopy:
    """A copy that a sync tool made, and the main file to which it belongs."""

    path: Path
    main: Path


def _main_stem(stem: str, is_known: Callable[[str], bool]) -> str | None:
    """Return the known stem if `stem` is `<known>-<HOST>` or `<known> (N)`. Else None."""
    for cut in range(1, len(stem)):
        head, tail = stem[:cut], stem[cut:]
        if not is_known(head):
            continue
        if _GOOGLE_TAIL.fullmatch(tail) or _ONEDRIVE_TAIL.fullmatch(tail):
            return head
    return None


def find_conflict_copies(invoicing_dir: str | os.PathLike[str]) -> list[ConflictCopy]:
    """Return the conflict copies in `Invoicing/` and `Invoicing/time/`, in name order.

    A file is a conflict copy if its stem is `<expected>-<HOST>` (OneDrive) or
    `<expected> (N)` (Google Drive). `<expected>` is the stem of a known file:
    `config`, `invoices`, `pay_periods`, `rates`, or a year in `time/`.
    The function only reads the folder. It changes nothing.
    """
    base = Path(invoicing_dir)
    places: list[tuple[Path, Callable[[str], bool], tuple[str, ...]]] = [
        (base, lambda stem: stem in MAIN_STEMS, MAIN_SUFFIXES),
        (base / TIME_DIR, lambda stem: _YEAR_STEM.fullmatch(stem) is not None, (".csv",)),
    ]
    found: list[ConflictCopy] = []
    for folder, is_known, suffixes in places:
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.suffix not in suffixes or is_known(path.stem):
                continue
            main = _main_stem(path.stem, is_known)
            if main is not None:
                found.append(ConflictCopy(path=path, main=folder / f"{main}{path.suffix}"))
    return found
