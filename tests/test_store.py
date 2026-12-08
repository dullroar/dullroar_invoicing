"""Tests for the safe file layer (spec 5 and 6.1)."""

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from dullroar_invoicing import store
from dullroar_invoicing.settings import RATES_HEADER, TIME_HEADER
from dullroar_invoicing.store import StoreError

HEADER = ["id", "date", "hours"]
ROW_1 = {"id": "aaaaaaaa", "date": "2026-11-24", "hours": "2.0"}
ROW_2 = {"id": "bbbbbbbb", "date": "2026-11-25", "hours": "1.5"}
NOW = datetime(2026, 11, 25, 15, 30, tzinfo=UTC)


class FlakyReplace:
    """Fail with `PermissionError` a number of times. Then do the real replace."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    def __call__(self, src, dst) -> None:
        self.calls += 1
        if self.calls <= self.failures:
            raise PermissionError("the file is in use")
        os.replace(src, dst)


def lock_kwargs(host="laptop-a", pid=100, alive=False, now=NOW):
    return {"now": lambda: now, "hostname": lambda: host, "pid": pid, "pid_alive": lambda _: alive}


def write_lock(folder: Path, host: str, pid: int, started: datetime) -> None:
    data = {"host": host, "pid": pid, "started": started.isoformat()}
    (folder / ".lock").write_text(yaml.safe_dump(data), encoding="utf-8")


# --- CSV format -------------------------------------------------------------


def test_write_format_is_utf8_without_bom_and_lf(tmp_path):
    path = tmp_path / "a.csv"
    rows = [{"id": "aaaaaaaa", "date": "2026-11-24", "hours": 'Café, "x"'}]
    store.atomic_write_csv(path, HEADER, rows)
    assert path.read_bytes() == 'id,date,hours\naaaaaaaa,2026-11-24,"Café, ""x"""\n'.encode()
    assert not path.with_suffix(".tmp").exists()


def test_write_and_read_round_trip(tmp_path):
    path = tmp_path / "a.csv"
    store.atomic_write_csv(path, HEADER, [ROW_1, ROW_2])
    assert store.read_rows(path, HEADER) == [ROW_1, ROW_2]


def test_header_can_be_one_line_with_commas(tmp_path):
    path = tmp_path / "rates.csv"
    row = {"client": "acme", "effective_from": "2026-07-01", "hourly_rate": Decimal("190.00")}
    store.atomic_write_csv(path, RATES_HEADER, [row])
    assert path.read_text(encoding="utf-8") == RATES_HEADER + "\nacme,2026-07-01,190.00\n"


def test_missing_key_and_none_become_empty(tmp_path):
    path = tmp_path / "a.csv"
    store.atomic_write_csv(path, HEADER, [{"id": "aaaaaaaa", "hours": None}])
    assert store.read_rows(path, HEADER) == [{"id": "aaaaaaaa", "date": "", "hours": ""}]


def test_unknown_column_is_an_error_and_keeps_the_old_file(tmp_path):
    path = tmp_path / "a.csv"
    store.atomic_write_csv(path, HEADER, [ROW_1])
    with pytest.raises(StoreError, match="unknown column: color") as error:
        store.atomic_write_csv(path, HEADER, [{"id": "cccccccc", "color": "red"}])
    assert str(path) in str(error.value)
    assert store.read_rows(path, HEADER) == [ROW_1]


def test_read_sample_time_file(data_root):
    rows = store.read_rows(data_root / "Invoicing" / "time" / "2026.csv", TIME_HEADER)
    assert rows
    assert list(rows[0]) == TIME_HEADER.split(",")


# --- Atomic replace ---------------------------------------------------------


def test_old_file_stays_complete_if_the_write_fails_half_way(tmp_path):
    path = tmp_path / "a.csv"
    store.atomic_write_csv(path, HEADER, [ROW_1, ROW_2])
    before = path.read_bytes()

    def failing_rows():
        yield {"id": "cccccccc", "date": "2026-11-26", "hours": "9.0"}
        raise RuntimeError("the writer failed")

    with pytest.raises(RuntimeError, match="the writer failed"):
        store.atomic_write_csv(path, HEADER, failing_rows())
    assert path.read_bytes() == before
    assert not path.with_suffix(".tmp").exists()


def test_retry_passes_after_3_permission_errors(tmp_path):
    path = tmp_path / "a.csv"
    store.atomic_write_csv(path, HEADER, [ROW_1])
    replace = FlakyReplace(3)
    sleeps = []
    store.atomic_write_csv(path, HEADER, [ROW_2], replace=replace, sleep=sleeps.append)
    assert replace.calls == 4
    assert sleeps == [store.REPLACE_SLEEP_SECONDS] * 3
    assert store.read_rows(path, HEADER) == [ROW_2]


def test_retry_gives_an_error_after_6_permission_errors(tmp_path):
    path = tmp_path / "a.csv"
    store.atomic_write_csv(path, HEADER, [ROW_1])
    replace = FlakyReplace(6)
    sleeps = []
    with pytest.raises(StoreError) as error:
        store.atomic_write_csv(path, HEADER, [ROW_2], replace=replace, sleep=sleeps.append)
    assert str(path) in str(error.value)
    assert replace.calls == 6
    assert len(sleeps) == 5
    assert store.read_rows(path, HEADER) == [ROW_1]
    assert not path.with_suffix(".tmp").exists()


# --- read_rows --------------------------------------------------------------


def test_header_mismatch_is_an_error_that_names_the_file(tmp_path):
    path = tmp_path / "rates.csv"
    path.write_text("client,rate\nacme,190.00\n", encoding="utf-8")
    with pytest.raises(StoreError) as error:
        store.read_rows(path, RATES_HEADER)
    assert str(path) in str(error.value)
    assert "header" in str(error.value)


def test_missing_file_is_an_error_that_names_the_file(tmp_path):
    path = tmp_path / "none.csv"
    with pytest.raises(StoreError) as error:
        store.read_rows(path, HEADER)
    assert str(path) in str(error.value)


def test_row_with_wrong_column_count_is_an_error(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("id,date,hours\naaaaaaaa,2026-11-24\n", encoding="utf-8")
    with pytest.raises(StoreError, match="line 2"):
        store.read_rows(path, HEADER)
    path.write_text("id,date,hours\naaaaaaaa,2026-11-24,2.0,extra\n", encoding="utf-8")
    with pytest.raises(StoreError, match="line 2"):
        store.read_rows(path, HEADER)


def test_read_accepts_a_bom(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes(b"\xef\xbb\xbfid,date,hours\naaaaaaaa,2026-11-24,2.0\n")
    assert store.read_rows(path, HEADER) == [ROW_1]


# --- append_rows ------------------------------------------------------------


def test_append_creates_the_file_with_the_header(tmp_path):
    path = tmp_path / "time" / "2027.csv"
    store.append_rows(path, HEADER, [ROW_1])
    assert path.read_text(encoding="utf-8") == "id,date,hours\naaaaaaaa,2026-11-24,2.0\n"


def test_append_keeps_the_rows_that_exist(tmp_path):
    path = tmp_path / "a.csv"
    store.append_rows(path, HEADER, [ROW_1])
    store.append_rows(path, HEADER, [ROW_2])
    assert store.read_rows(path, HEADER) == [ROW_1, ROW_2]


def test_append_to_a_file_with_a_wrong_header_changes_nothing(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("id,day\naaaaaaaa,2026-11-24\n", encoding="utf-8")
    with pytest.raises(StoreError):
        store.append_rows(path, HEADER, [ROW_2])
    assert path.read_text(encoding="utf-8") == "id,day\naaaaaaaa,2026-11-24\n"


# --- Lock -------------------------------------------------------------------


def test_lock_is_created_when_absent(tmp_path):
    result = store.acquire_lock(tmp_path, **lock_kwargs())
    assert result.acquired and not result.took_over and result.warning == ""
    data = yaml.safe_load((tmp_path / ".lock").read_text(encoding="utf-8"))
    assert data == {"host": "laptop-a", "pid": 100, "started": NOW.isoformat()}
    assert store.read_lock(tmp_path) == store.LockInfo("laptop-a", 100, NOW)


def test_lock_take_over_for_a_dead_pid_on_the_same_host(tmp_path):
    write_lock(tmp_path, "laptop-a", 55, NOW - timedelta(minutes=5))
    result = store.acquire_lock(tmp_path, **lock_kwargs(alive=False))
    assert result.acquired and result.took_over
    assert result.holder.pid == 55
    assert store.read_lock(tmp_path).pid == 100


def test_live_lock_on_the_same_host_gives_a_warning(tmp_path):
    write_lock(tmp_path, "laptop-a", 55, NOW - timedelta(minutes=5))
    result = store.acquire_lock(tmp_path, **lock_kwargs(alive=True))
    assert not result.acquired
    assert "laptop-a" in result.warning
    assert store.read_lock(tmp_path).pid == 55


def test_recent_lock_of_another_host_gives_a_warning(tmp_path):
    started = NOW - timedelta(hours=11, minutes=59)
    write_lock(tmp_path, "laptop-b", 55, started)
    # The pid check is for the same host only. So "not alive" must not matter here.
    result = store.acquire_lock(tmp_path, **lock_kwargs(alive=False))
    assert not result.acquired and not result.took_over
    assert result.holder == store.LockInfo("laptop-b", 55, started)
    assert "laptop-b" in result.warning
    assert "2026-11-25 03:31 UTC" in result.warning
    assert store.read_lock(tmp_path).host == "laptop-b"


def test_force_takes_a_recent_lock_of_another_host(tmp_path):
    write_lock(tmp_path, "laptop-b", 55, NOW - timedelta(hours=1))
    result = store.acquire_lock(tmp_path, force=True, **lock_kwargs())
    assert result.acquired and result.took_over
    assert result.holder.host == "laptop-b"
    assert store.read_lock(tmp_path).host == "laptop-a"


def test_old_lock_is_taken_over(tmp_path):
    write_lock(tmp_path, "laptop-b", 55, NOW - timedelta(hours=12))
    result = store.acquire_lock(tmp_path, **lock_kwargs(alive=True))
    assert result.acquired and result.took_over
    assert store.read_lock(tmp_path) == store.LockInfo("laptop-a", 100, NOW)


def test_lock_of_this_process_is_kept(tmp_path):
    started = NOW - timedelta(hours=2)
    write_lock(tmp_path, "laptop-a", 100, started)
    result = store.acquire_lock(tmp_path, **lock_kwargs(alive=True))
    assert result.acquired and not result.took_over
    assert store.read_lock(tmp_path).started == started


def test_lock_file_that_cannot_be_read_is_replaced(tmp_path):
    (tmp_path / ".lock").write_text("not: [a lock", encoding="utf-8")
    assert store.read_lock(tmp_path) is None
    result = store.acquire_lock(tmp_path, **lock_kwargs())
    assert result.acquired
    assert store.read_lock(tmp_path).pid == 100


def test_release_removes_only_the_lock_of_this_process(tmp_path):
    store.acquire_lock(tmp_path, **lock_kwargs())
    assert not store.release_lock(tmp_path, hostname=lambda: "laptop-b", pid=100)
    assert not store.release_lock(tmp_path, hostname=lambda: "laptop-a", pid=101)
    assert (tmp_path / ".lock").exists()
    assert store.release_lock(tmp_path, hostname=lambda: "laptop-a", pid=100)
    assert not (tmp_path / ".lock").exists()
    assert not store.release_lock(tmp_path, hostname=lambda: "laptop-a", pid=100)


def test_default_clock_host_and_pid(tmp_path):
    result = store.acquire_lock(tmp_path)
    assert result.acquired
    info = store.read_lock(tmp_path)
    assert info.pid == os.getpid()
    assert info.started.tzinfo is not None
    assert store.release_lock(tmp_path)


def test_pid_is_alive():
    assert store.pid_is_alive(os.getpid())
    assert not store.pid_is_alive(0)
    assert not store.pid_is_alive(-1)


# --- Conflict copies --------------------------------------------------------


def test_sample_data_has_no_conflict_copies(data_root):
    assert store.find_conflict_copies(data_root / "Invoicing") == []


def test_conflict_copy_names(data_root):
    base = data_root / "Invoicing"
    copies = [
        base / "invoices-LAPTOP-B.csv",
        base / "invoices (1).csv",
        base / "pay_periods-DESKTOP.csv",
        base / "config (2).yaml",
        base / "time" / "2026-LAPTOP-B.csv",
        base / "time" / "2026 (1).csv",
    ]
    not_copies = [
        base / "notes.csv",
        base / "invoices.tmp",
        base / "invoices-LAPTOP-B.csv.merged-20261125",
        base / "invoices(1).csv",
        base / "invoices (x).csv",
        base / "time" / "2025.csv",
        base / "time" / "notes-LAPTOP-B.csv",
        base / "time" / "20261.csv",
        base / "backups" / "invoices-LAPTOP-B.csv",
    ]
    (base / "backups").mkdir()
    for path in copies + not_copies:
        path.write_text("x\n", encoding="utf-8")

    found = store.find_conflict_copies(base)

    assert sorted(item.path for item in found) == sorted(copies)
    mains = {item.path.name: item.main for item in found}
    assert mains["invoices-LAPTOP-B.csv"] == base / "invoices.csv"
    assert mains["invoices (1).csv"] == base / "invoices.csv"
    assert mains["pay_periods-DESKTOP.csv"] == base / "pay_periods.csv"
    assert mains["config (2).yaml"] == base / "config.yaml"
    assert mains["2026-LAPTOP-B.csv"] == base / "time" / "2026.csv"
    assert mains["2026 (1).csv"] == base / "time" / "2026.csv"


def test_normal_year_file_is_not_a_conflict_copy(tmp_path):
    (tmp_path / "time").mkdir()
    (tmp_path / "time" / "2026.csv").write_text("x\n", encoding="utf-8")
    (tmp_path / "invoices.csv").write_text("x\n", encoding="utf-8")
    assert store.find_conflict_copies(tmp_path) == []


def test_missing_folder_has_no_conflict_copies(tmp_path):
    assert store.find_conflict_copies(tmp_path / "none") == []


def test_store_does_not_use_binary_fractions_type():
    source = Path(store.__file__).read_text(encoding="utf-8")
    assert "float" not in source
