"""The DuckDB views, the saved queries, `inv sql` and the shell loop (spec 6.2)."""

import io
from datetime import date
from decimal import Decimal

import pytest

from dullroar_invoicing import db, settings
from dullroar_invoicing.cli import main

QUERIES = ["billed_by_month", "hours_by_client_year", "unbilled", "unpaid"]


def _invoicing(data_root):
    return data_root / settings.INVOICING_DIR


def _no_duckdb_file(folder):
    return not [path for path in folder.rglob("*") if ".duckdb" in path.name]


def test_views_read_the_csv_files(data_root, today):
    con = db.connect(data_root, today)
    assert con.execute("SELECT count(*) FROM time_entries").fetchone() == (13,)
    assert con.execute("SELECT count(*) FROM rates").fetchone() == (4,)
    assert con.execute("SELECT count(*) FROM invoices").fetchone() == (2,)
    assert con.execute("SELECT count(*) FROM pay_periods").fetchone() == (26,)


def test_views_have_explicit_types(data_root, today):
    con = db.connect(data_root, today)
    row = con.execute(
        "SELECT date, hours, invoice_id FROM time_entries WHERE id = 'a2b3c4d5'"
    ).fetchone()
    assert row == (date(2026, 6, 30), Decimal("3.00"), None)
    row = con.execute(
        "SELECT number, amount, paid_date FROM invoices WHERE invoice_id = 'p3x8km5d'"
    ).fetchone()
    assert row == (2, Decimal("1080.00"), None)


def test_description_with_a_comma_is_one_column(data_root, today):
    con = db.connect(data_root, today)
    row = con.execute("SELECT description FROM time_entries WHERE id = 'u4v5w6x7'").fetchone()
    assert row == ("Analyses: Sample ticket 1004, sample column C.",)


def test_conflict_copy_is_not_read(data_root, today):
    time_dir = _invoicing(data_root) / "time"
    line = "zzzz2345,2026-11-20,acme,9.0,Meetings: Sample conflict.,\n"
    for name in ("2026-HOST.csv", "2026 (1).csv"):
        (time_dir / name).write_text(settings.TIME_HEADER + "\n" + line, encoding="utf-8")
    assert db.year_files(_invoicing(data_root)) == ["time/2026.csv"]
    con = db.connect(data_root, today)
    assert con.execute("SELECT count(*) FROM time_entries").fetchone() == (13,)
    assert con.execute("SELECT id FROM time_entries WHERE id = 'zzzz2345'").fetchall() == []


def test_all_real_year_files_are_read(data_root, today):
    time_dir = _invoicing(data_root) / "time"
    line = "yyyy2345,2025-12-30,acme,1.0,Meetings: Sample old entry.,\n"
    (time_dir / "2025.csv").write_text(settings.TIME_HEADER + "\n" + line, encoding="utf-8")
    con = db.connect(data_root, today)
    assert con.execute("SELECT count(*) FROM time_entries").fetchone() == (14,)


@pytest.mark.parametrize("old_is_crlf", [True, False])
def test_year_files_with_different_line_endings(data_root, today, old_is_crlf):
    crlf, lf = bytes([13, 10]).decode(), bytes([10]).decode()
    old_end, new_end = (crlf, lf) if old_is_crlf else (lf, crlf)
    time_dir = _invoicing(data_root) / "time"
    current = time_dir / "2026.csv"
    lines = current.read_text(encoding="utf-8").splitlines()
    current.write_bytes((new_end.join(lines) + new_end).encode("utf-8"))
    old = [settings.TIME_HEADER, "yyyy2345,2025-12-30,acme,1.0,Meetings: Sample old entry.,"]
    (time_dir / "2025.csv").write_bytes((old_end.join(old) + old_end).encode("utf-8"))
    con = db.connect(data_root, today)
    assert con.execute("SELECT count(*) FROM time_entries").fetchone() == (14,)


def test_connect_creates_the_file_of_the_current_year(data_root):
    new_file = _invoicing(data_root) / "time" / "2027.csv"
    assert not new_file.exists()
    con = db.connect(data_root, date(2027, 1, 2))
    assert new_file.read_text(encoding="utf-8") == settings.TIME_HEADER + "\n"
    assert con.execute("SELECT count(*) FROM time_entries").fetchone() == (13,)


def test_connect_works_with_only_an_empty_year_file(tmp_path, today):
    settings.init_skeleton(tmp_path, today)
    con = db.connect(tmp_path, today)
    assert con.execute("SELECT count(*) FROM priced_entries").fetchone() == (0,)


def test_connect_without_the_invoicing_folder_is_an_error(tmp_path, today):
    with pytest.raises(db.DbError) as exc:
        db.connect(tmp_path, today)
    assert "\n" not in str(exc.value)
    assert not (tmp_path / settings.INVOICING_DIR).exists()


def test_no_duckdb_file_is_created(data_root, today, capsys):
    con = db.connect(data_root, today)
    for name in QUERIES:
        db.run_query(con, name)
    con.close()
    assert _no_duckdb_file(data_root)


def test_saved_queries_are_found_from_any_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert db.list_queries() == QUERIES
    assert db.read_query("unbilled").strip().endswith(";")


@pytest.mark.parametrize("name", QUERIES)
def test_each_saved_query_runs(name, data_root, today):
    con = db.connect(data_root, today)
    assert con.sql(db.read_query(name)).fetchall()


def test_unbilled_query_gives_only_entries_without_invoice(data_root, today):
    con = db.connect(data_root, today)
    result = con.sql(db.read_query("unbilled"))
    rows = result.fetchall()
    assert len(rows) == 9
    ids = {row[result.columns.index("id")] for row in rows}
    assert "a2b3c4d5" in ids
    assert "j2k3m4n5" not in ids


def test_unpaid_query(data_root, today):
    con = db.connect(data_root, today)
    result = con.sql(db.read_query("unpaid"))
    rows = result.fetchall()
    assert [row[result.columns.index("invoice_id")] for row in rows] == ["p3x8km5d"]


def test_hours_by_client_year_query(data_root, today):
    con = db.connect(data_root, today)
    result = con.sql(db.read_query("hours_by_client_year"))
    hours = result.columns.index("hours")
    totals = {(row[0], row[1]): row[hours] for row in result.fetchall()}
    assert totals == {("acme", 2026): Decimal("13.00"), ("beta", 2026): Decimal("20.50")}


def test_billed_by_month_query(data_root, today):
    con = db.connect(data_root, today)
    result = con.sql(db.read_query("billed_by_month"))
    amount = result.columns.index("amount")
    totals = {(row[0], row[1]): row[amount] for row in result.fetchall()}
    assert totals == {
        ("2026-08", "beta"): Decimal("990.00"),
        ("2026-09", "beta"): Decimal("1080.00"),
    }


def test_unknown_query_name_is_an_error():
    for name in ("no_such_query", "views", "../pyproject"):
        with pytest.raises(db.DbError) as exc:
            db.read_query(name)
        assert "\n" not in str(exc.value)


# --- inv sql ----------------------------------------------------------------


def test_inv_sql_prints_a_table(data_root, capsys):
    assert main(["sql", "unbilled"]) == 0
    captured = capsys.readouterr()
    # A narrow terminal can hide the middle columns. The first columns always show.
    assert "client" in captured.out
    assert "2026-06-30" in captured.out
    assert "acme" in captured.out
    assert "│" in captured.out
    assert captured.err == ""
    assert _no_duckdb_file(data_root)


def test_inv_sql_list(capsys):
    assert main(["sql", "--list"]) == 0
    assert capsys.readouterr().out.split() == QUERIES


def test_inv_sql_unknown_name_is_a_one_line_error(data_root, capsys):
    assert main(["sql", "no_such_query"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert captured.err.startswith("inv sql: ")
    assert "no_such_query" in captured.err


def test_inv_sql_without_a_name_is_a_one_line_error(capsys):
    assert main(["sql"]) == 1
    assert capsys.readouterr().err.count("\n") == 1


def test_inv_sql_without_a_data_root_is_a_one_line_error(capsys):
    assert main(["sql", "unbilled"]) == 1
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "inv init" in err


# --- inv shell --------------------------------------------------------------


def test_shell_runs_a_statement_and_stops_at_quit(data_root, today, capsys):
    con = db.connect(data_root, today)
    stream = io.StringIO(
        "SELECT count(*) AS entry_count FROM time_entries;\n.quit\nSELECT 424242 AS not_run;\n"
    )
    assert db.run_shell(con, stream) == 1
    out = capsys.readouterr().out
    assert "entry_count" in out
    assert "13" in out
    assert "not_run" not in out
    assert stream.readline().startswith("SELECT 424242")


def test_shell_reads_a_statement_of_many_lines(data_root, today, capsys):
    con = db.connect(data_root, today)
    stream = io.StringIO("SELECT client,\n  sum(hours) AS total_hours\nFROM time_entries\n")
    assert db.run_shell(con, stream) == 0  # No `;`: the statement does not run.
    assert "total_hours" not in capsys.readouterr().out
    stream = io.StringIO(
        "SELECT client,\n\n  sum(hours) AS total_hours\nFROM time_entries\nGROUP BY client;\n"
    )
    assert db.run_shell(con, stream) == 1
    out = capsys.readouterr().out
    assert "total_hours" in out
    assert "20.50" in out


def test_shell_continues_after_an_sql_error(data_root, today, capsys):
    con = db.connect(data_root, today)
    stream = io.StringIO("SELECT * FROM no_such_table;\nSELECT 7 AS after_error;\n.quit\n")
    out = io.StringIO()
    assert db.run_shell(con, stream, out) == 1
    assert out.getvalue().startswith("Error: ")
    assert out.getvalue().count("\n") == 1
    assert "after_error" in capsys.readouterr().out


def test_shell_reads_the_keyboard_with_the_prompt(data_root, today, monkeypatch, capsys):
    con = db.connect(data_root, today)
    lines = iter(["SELECT 5", "AS five;", ".quit"])
    prompts = []

    def fake_input(prompt):
        prompts.append(prompt)
        return next(lines)

    monkeypatch.setattr("builtins.input", fake_input)
    assert db.run_shell(con) == 1
    assert prompts == [db.PROMPT, db.MORE_PROMPT, db.PROMPT]
    assert db.PROMPT == "duckdb> "
    assert "five" in capsys.readouterr().out


def test_inv_shell_ends_at_the_end_of_the_input(data_root, monkeypatch, capsys):
    def fake_input(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", fake_input)
    assert main(["shell"]) == 0
    assert _no_duckdb_file(data_root)


def test_inv_shell_without_a_data_root_is_a_one_line_error(capsys):
    assert main(["shell"]) == 1
    assert capsys.readouterr().err.count("\n") == 1
