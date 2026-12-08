"""Tests of the doctor checks and the merge of conflict copies (spec 6.1 and 11.4)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from dullroar_invoicing import doctor, store
from dullroar_invoicing.cli import main
from dullroar_invoicing.settings import ENV_DATA_ROOT, INVOICES_HEADER, TIME_HEADER

TODAY = date(2026, 10, 1)  # pay_periods.csv of the sample data ends 2026-12-12.
NOW = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def clean_root(data_root):
    """The sample data with a PDF file for each invoice. It has no findings."""
    for row in invoice_rows(data_root):
        path = data_root / row["pdf_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4 sample\n")
    return data_root


def inv_dir(root):
    return root / "Invoicing"


def time_path(root, year=2026):
    return inv_dir(root) / "time" / f"{year}.csv"


def time_rows(root, year=2026):
    return store.read_rows(time_path(root, year), TIME_HEADER)


def invoice_rows(root):
    return store.read_rows(inv_dir(root) / "invoices.csv", INVOICES_HEADER)


def add_time_row(root, **values):
    row = {
        "id": "zz22zz22",
        "date": "2026-09-15",
        "client": "beta",
        "hours": "1.0",
        "description": "Meetings: Sample extra.",
        "invoice_id": "",
    }
    row.update(values)
    store.append_rows(time_path(root), TIME_HEADER, [row])
    return row


def add_invoice_row(root, **values):
    row = dict(invoice_rows(root)[0])
    row.update(values)
    store.append_rows(inv_dir(root) / "invoices.csv", INVOICES_HEADER, [row])
    return row


def write_lock(root, host="other-host", pid=1, age=timedelta(minutes=5), now=NOW):
    started = (now - age).isoformat()
    lock = inv_dir(root) / ".lock"
    lock.write_text(f"host: {host}\npid: {pid}\nstarted: '{started}'\n", encoding="utf-8")
    return lock


def codes(findings):
    return [finding.code for finding in findings]


# --- The checks -----------------------------------------------------------------


def test_clean_data_has_no_findings(clean_root):
    assert doctor.run_checks(clean_root, TODAY) == []
    assert doctor.quick_checks(clean_root, TODAY) == []


def test_findings_are_one_line(clean_root):
    add_time_row(clean_root, client="nobody")
    for finding in doctor.run_checks(clean_root, TODAY):
        assert finding.level in (doctor.ERROR, doctor.WARNING)
        assert "\n" not in finding.text


def test_config_missing(clean_root):
    (inv_dir(clean_root) / "config.yaml").unlink()
    found = doctor.check_config(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "config")]
    assert "missing" in found[0].text


def test_config_not_valid(clean_root):
    path = inv_dir(clean_root) / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\nsurprise: 1\n", encoding="utf-8")
    found = doctor.check_config(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "config")]
    assert "surprise" in found[0].text


def test_data_root_not_found(tmp_path):
    for root in (None, tmp_path / "absent", tmp_path):
        found = doctor.run_checks(root, TODAY)
        assert [(f.level, f.code) for f in found] == [("error", "data-root")]


def test_lock_held_elsewhere(clean_root):
    write_lock(clean_root)
    found = doctor.check_lock(clean_root, now=NOW, hostname="this-host")
    assert [(f.level, f.code) for f in found] == [("warning", "lock")]
    assert "other-host" in found[0].text


def test_lock_that_does_not_count(clean_root):
    assert doctor.check_lock(clean_root, now=NOW) == []  # No lock file.
    write_lock(clean_root, age=timedelta(hours=13))
    assert doctor.check_lock(clean_root, now=NOW, hostname="this-host") == []
    write_lock(clean_root, host="this-host", pid=42)
    assert doctor.check_lock(clean_root, now=NOW, hostname="this-host", pid=42) == []
    dead = doctor.check_lock(
        clean_root, now=NOW, hostname="this-host", pid=7, pid_alive=lambda pid: False
    )
    assert dead == []
    alive = doctor.check_lock(
        clean_root, now=NOW, hostname="this-host", pid=7, pid_alive=lambda pid: True
    )
    assert codes(alive) == ["lock"]


def test_conflict_copies(clean_root):
    store.atomic_write_csv(inv_dir(clean_root) / "time" / "2026-OTHERHOST.csv", TIME_HEADER, [])
    store.atomic_write_csv(inv_dir(clean_root) / "invoices (1).csv", INVOICES_HEADER, [])
    found = doctor.check_conflict_copies(clean_root)
    assert [(f.level, f.code) for f in found] == [("warning", "conflict-copy")] * 2
    assert "invoices (1).csv" in found[0].text
    assert "time/2026-OTHERHOST.csv" in found[1].text


def test_time_entries_without_a_rate(clean_root):
    add_time_row(clean_root, id="aa22aa22", client="beta", date="2026-07-31")  # Before the rate.
    add_time_row(clean_root, id="bb22bb22", client="beta", date="2026-08-01")  # On the first day.
    found = doctor.check_rates(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "no-rate")]
    assert "aa22aa22" in found[0].text


def test_time_entries_with_an_unknown_client(clean_root):
    add_time_row(clean_root, client="nobody")
    found = doctor.check_clients(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "unknown-client")]
    assert "zz22zz22" in found[0].text


def test_billed_entries_with_an_unknown_invoice(clean_root):
    add_time_row(clean_root, invoice_id="qq99qq99")
    found = doctor.check_invoice_ids(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "unknown-invoice")]
    assert "zz22zz22" in found[0].text
    assert "qq99qq99" in found[0].text


def test_invoices_with_a_missing_pdf(clean_root):
    row = invoice_rows(clean_root)[1]
    (clean_root / row["pdf_path"]).unlink()
    found = doctor.check_pdf_paths(clean_root)
    assert [(f.level, f.code) for f in found] == [("warning", "pdf-missing")]
    assert row["invoice_id"] in found[0].text


def test_duplicate_numbers(clean_root):
    add_invoice_row(clean_root, invoice_id="dd22dd22", number="1", status="void")
    add_invoice_row(clean_root, invoice_id="ee22ee22", number="1", client="acme")
    assert doctor.check_duplicate_numbers(clean_root) == []  # Void, or a different client.
    add_invoice_row(clean_root, invoice_id="ff22ff22", number="1")
    found = doctor.check_duplicate_numbers(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "duplicate-number")]
    assert "n7w4hq2c" in found[0].text
    assert "ff22ff22" in found[0].text
    assert "dd22dd22" not in found[0].text


def test_pay_periods_end_in_less_than_30_days(clean_root):
    assert doctor.check_pay_periods(clean_root, date(2026, 11, 12)) == []  # 30 days.
    found = doctor.check_pay_periods(clean_root, date(2026, 11, 13))  # 29 days.
    assert [(f.level, f.code) for f in found] == [("warning", "pay-periods")]
    assert found[0].text == "pay_periods.csv ends 2026-12-12; add next year's pay schedule"


def test_header_mismatch(clean_root):
    path = inv_dir(clean_root) / "rates.csv"
    path.write_text("client,from,rate\nbeta,2026-08-01,180.00\n", encoding="utf-8")
    time_path(clean_root, 2025).write_text("id,date\n", encoding="utf-8")
    found = doctor.check_headers(clean_root)
    assert [(f.level, f.code) for f in found] == [("error", "header-mismatch")] * 2
    assert "rates.csv" in found[0].text
    assert "2025.csv" in found[1].text
    # The other checks do not raise an error for the bad files.
    assert "header-mismatch" in codes(doctor.run_checks(clean_root, TODAY))


def test_quick_checks_are_a_subset(clean_root):
    add_time_row(clean_root, id="aa22aa22", date="2026-07-31")  # no-rate
    add_time_row(clean_root, id="bb22bb22", invoice_id="qq99qq99")  # Not a quick check.
    store.atomic_write_csv(inv_dir(clean_root) / "time" / "2026-OTHERHOST.csv", TIME_HEADER, [])
    quick = codes(doctor.quick_checks(clean_root, date(2026, 12, 1)))
    assert sorted(quick) == ["conflict-copy", "no-rate", "pay-periods"]
    full = codes(doctor.run_checks(clean_root, date(2026, 12, 1)))
    assert set(quick) < set(full)
    assert "unknown-invoice" in full


# --- Merge of conflict copies -----------------------------------------------------


def write_onedrive_copy(root):
    """A copy with one row that is the same, one row that differs and one new row."""
    rows = time_rows(root)
    same, differs = dict(rows[0]), dict(rows[1])
    differs["hours"] = "9.0"
    new = {
        "id": "nn22nn22",
        "date": "2026-11-20",
        "client": "acme",
        "hours": "1.5",
        "description": "Meetings: Sample from the other laptop.",
        "invoice_id": "",
    }
    copy = inv_dir(root) / "time" / "2026-OTHERHOST.csv"
    store.atomic_write_csv(copy, TIME_HEADER, [same, differs, new])
    return copy, differs, new


def test_merge_onedrive_copy_with_a_new_row_and_a_differing_row(clean_root):
    copy, differs, new = write_onedrive_copy(clean_root)
    before = time_rows(clean_root)

    results = doctor.merge_conflicts(clean_root, TODAY)

    assert len(results) == 1
    result = results[0]
    assert result.merged
    assert result.added == 1
    assert len(result.differences) == 1
    assert differs["id"] in result.differences[0]
    assert "hours: main '2.5', copy '9.0'" in result.differences[0]
    after = time_rows(clean_root)
    assert after == [*before, new]  # The main file wins. The new row is at the end.
    renamed = copy.with_name("2026-OTHERHOST.csv.merged-20261001")
    assert result.renamed_to == renamed
    assert not copy.exists()
    assert renamed.is_file()  # The copy is never deleted.
    assert len(store.read_rows(renamed, TIME_HEADER)) == 3
    assert store.find_conflict_copies(inv_dir(clean_root)) == []
    assert doctor.merge_conflicts(clean_root, TODAY) == []
    assert doctor.run_checks(clean_root, TODAY) == []


def test_merge_invoices_copy_by_invoice_id(clean_root):
    rows = invoice_rows(clean_root)
    differs = {**rows[1], "paid_date": "2026-09-18"}
    new = {**rows[0], "invoice_id": "nn22nn22", "number": "3", "status": "void"}
    copy = inv_dir(clean_root) / "invoices (1).csv"
    store.atomic_write_csv(copy, INVOICES_HEADER, [differs, new])

    (result,) = doctor.merge_conflicts(clean_root, TODAY)

    assert result.added == 1
    assert "paid_date: main '', copy '2026-09-18'" in result.differences[0]
    assert invoice_rows(clean_root) == [*rows, new]
    assert (inv_dir(clean_root) / "invoices (1).csv.merged-20261001").is_file()


def test_merge_does_not_add_an_entry_that_is_in_a_different_year_file(clean_root):
    moved = {**time_rows(clean_root)[0], "date": "2025-12-30"}
    store.atomic_write_csv(time_path(clean_root, 2025), TIME_HEADER, [])
    copy = inv_dir(clean_root) / "time" / "2025-OTHERHOST.csv"
    store.atomic_write_csv(copy, TIME_HEADER, [moved])

    (result,) = doctor.merge_conflicts(clean_root, TODAY)

    assert result.added == 0
    assert len(result.differences) == 1
    assert time_rows(clean_root, 2025) == []


def test_merge_keeps_a_copy_that_it_cannot_merge(clean_root):
    rates_copy = inv_dir(clean_root) / "rates-OTHERHOST.csv"
    rates_copy.write_text("client,effective_from,hourly_rate\n", encoding="utf-8")
    bad_copy = inv_dir(clean_root) / "time" / "2026 (2).csv"
    bad_copy.write_text("id,date\n", encoding="utf-8")
    before = time_rows(clean_root)

    results = doctor.merge_conflicts(clean_root, TODAY)

    assert [result.merged for result in results] == [False, False]
    assert "by hand" in results[0].message
    assert "header" in results[1].message
    assert rates_copy.is_file()
    assert bad_copy.is_file()
    assert time_rows(clean_root) == before
    for result in results:
        assert all("\n" not in line for line in result.lines())


def test_merge_does_not_overwrite_an_old_merged_copy(clean_root):
    copy, _, _ = write_onedrive_copy(clean_root)
    old = copy.with_name("2026-OTHERHOST.csv.merged-20261001")
    old.write_text("old\n", encoding="utf-8")

    (result,) = doctor.merge_conflicts(clean_root, TODAY)

    assert result.renamed_to == copy.with_name("2026-OTHERHOST.csv.merged-20261001-2")
    assert old.read_text(encoding="utf-8") == "old\n"


# --- inv doctor -----------------------------------------------------------------


def test_cli_doctor_clean_data_exits_zero(clean_root, capsys):
    assert main(["doctor"], today=TODAY) == 0
    assert capsys.readouterr().out.strip() == "No problems found."


def test_cli_doctor_warnings_only_exits_zero(data_root, capsys):
    # The sample data has no PDF files. That is a warning, not an error.
    assert main(["doctor"], today=TODAY) == 0
    out = capsys.readouterr().out
    assert "WARNING  pdf-missing:" in out
    assert "Errors: 0. Warnings: 2." in out


def test_cli_doctor_error_exits_one(clean_root, capsys):
    add_time_row(clean_root, client="nobody")
    assert main(["doctor"], today=TODAY) == 1
    out = capsys.readouterr().out
    assert "ERROR    unknown-client:" in out
    assert "ERROR    no-rate:" in out
    assert "Errors: 2. Warnings: 0." in out


def test_cli_doctor_without_data_root_exits_one(capsys):
    assert main(["doctor"], today=TODAY) == 1
    assert "inv init" in capsys.readouterr().out


def test_cli_doctor_data_root_that_is_absent(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(ENV_DATA_ROOT, str(tmp_path / "absent"))
    assert main(["doctor", "--merge-conflicts"], today=TODAY) == 1
    assert "data-root" in capsys.readouterr().out


def test_cli_doctor_merge_conflicts(clean_root, capsys):
    copy, differs, new = write_onedrive_copy(clean_root)
    assert main(["doctor"], today=TODAY) == 0
    assert "WARNING  conflict-copy:" in capsys.readouterr().out

    assert main(["doctor", "--merge-conflicts"], today=TODAY) == 0
    out = capsys.readouterr().out
    assert "rows added: 1, rows that differ: 1." in out
    assert differs["id"] in out
    assert "2026-OTHERHOST.csv.merged-20261001" in out
    assert "No problems found." in out
    assert new in time_rows(clean_root)
    assert not copy.exists()

    assert main(["doctor", "--merge-conflicts"], today=TODAY) == 0
    assert "No conflict copies." in capsys.readouterr().out


def test_cli_doctor_does_not_merge_when_another_host_has_the_lock(clean_root, capsys):
    copy, _, _ = write_onedrive_copy(clean_root)
    before = time_rows(clean_root)
    write_lock(clean_root, now=datetime.now(UTC))
    assert main(["doctor", "--merge-conflicts"], today=TODAY) == 1
    error = capsys.readouterr().err.strip()
    assert error.startswith("inv doctor: ")
    assert "other-host" in error
    assert copy.is_file()
    assert time_rows(clean_root) == before
