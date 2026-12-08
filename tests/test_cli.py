from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from dullroar_invoicing import store
from dullroar_invoicing.cli import main, parse_date, parse_hours
from dullroar_invoicing.settings import INVOICES_HEADER, TIME_HEADER

TODAY = date(2026, 3, 15)
UNBILLED_ID = "a2b3c4d5"  # 2026-06-30, acme
BILLED_ID = "j2k3m4n5"  # 2026-08-11, beta, on an invoice
SAMPLE_ROWS = 13

COMMANDS = [
    "init",
    "add",
    "list",
    "edit",
    "rm",
    "invoice",
    "invoices",
    "sent",
    "paid",
    "void",
    "sql",
    "shell",
    "import",
    "doctor",
    "backup",
    "gui",
]


def test_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for command in COMMANDS:
        assert command in out


@pytest.mark.parametrize("command", COMMANDS)
def test_subcommand_help_exists(command, capsys):
    with pytest.raises(SystemExit) as exc:
        main([command, "--help"])
    assert exc.value.code == 0


def test_import_kinds(capsys):
    assert main(["import", "report"]) == 2
    assert main(["import", "pdfs", "some/folder"]) == 2


def test_sql_list_and_invoice_modes(capsys):
    # No data root is set. So the command stops with a one-line error.
    assert main(["invoice", "client", "--preview"]) == 1
    assert "inv init" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["invoice", "client", "--preview", "--finalize"])


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "usage" in capsys.readouterr().out.lower()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-01-05", date(2026, 1, 5)),
        ("1/5", date(2026, 1, 5)),
        ("12/31/2025", date(2025, 12, 31)),
        ("today", TODAY),
        ("yesterday", date(2026, 3, 14)),
        ("-0", TODAY),
        ("-3", date(2026, 3, 12)),
        ("-30", date(2026, 2, 13)),
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text, TODAY) == expected


@pytest.mark.parametrize("text", ["", "abc", "2026-13-01", "2/30", "13/1", "1/2/26", "tomorrow"])
def test_parse_date_bad(text):
    with pytest.raises(ValueError) as exc:
        parse_date(text, TODAY)
    assert "\n" not in str(exc.value)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2.5", Decimal("2.5")),
        ("3", Decimal(3)),
        ("2:30", Decimal("2.5")),
        ("2h30", Decimal("2.5")),
        ("0:15", Decimal("0.25")),
        ("1h0", Decimal(1)),
    ],
)
def test_parse_hours(text, expected):
    assert parse_hours(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "2:60", "2h75", "-1", "1.2.3", "2:"])
def test_parse_hours_bad(text):
    with pytest.raises(ValueError) as exc:
        parse_hours(text)
    assert "\n" not in str(exc.value)


# --- inv add, list, edit, rm --------------------------------------------------


def time_rows(data_root, year=2026):
    path = data_root / "Invoicing" / "time" / f"{year}.csv"
    return store.read_rows(path, TIME_HEADER)


def one_line_error(capsys, command):
    captured = capsys.readouterr()
    error = captured.err.strip()
    assert error.startswith(f"inv {command}: ")
    assert "\n" not in error
    return error


def write_lock_of_other_host(data_root, age=timedelta(minutes=5)):
    started = (datetime.now(UTC) - age).isoformat()
    lock = data_root / "Invoicing" / ".lock"
    lock.write_text(f"host: other-host\npid: 1\nstarted: '{started}'\n", encoding="utf-8")
    return lock


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-01-05", "2026-01-05"),
        ("1/5", "2026-01-05"),
        ("12/31/2025", "2025-12-31"),
        ("today", "2026-03-15"),
        ("yesterday", "2026-03-14"),
        ("-3", "2026-03-12"),
    ],
)
def test_add_date_forms(data_root, capsys, text, expected):
    assert main(["add", "acme", "2", "Meeting: date form", "--date", text], today=TODAY) == 0
    row = time_rows(data_root, int(expected[:4]))[-1]
    assert row["date"] == expected
    assert row["client"] == "acme"
    assert row["description"] == "Meetings: date form."
    assert row["invoice_id"] == ""
    assert row["id"] in capsys.readouterr().out


def test_add_without_date_uses_today(data_root):
    assert main(["add", "beta", "1", "Meetings: no date"], today=TODAY) == 0
    assert time_rows(data_root)[-1]["date"] == "2026-03-15"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("2.5", "2.5"), ("2:30", "2.5"), ("2h30", "2.5"), ("3", "3.0"), ("0:15", "0.25")],
)
def test_add_hours_forms(data_root, text, expected):
    assert main(["add", "acme", text, "Meetings: hours form"], today=TODAY) == 0
    assert time_rows(data_root)[-1]["hours"] == expected


def test_add_category_option_and_free_text_give_the_same_description(data_root):
    assert main(["add", "beta", "2", "Meetings: standup. Analysis: ADO 1234"], today=TODAY) == 0
    argv = ["add", "beta", "2", "-c", "meetings", "standup", "-c", "ANALYSIS", "ADO 1234"]
    assert main(argv, today=TODAY) == 0
    free, option = time_rows(data_root)[-2:]
    assert free["description"] == "Meetings: standup. Analyses: ADO 1234."
    assert option["description"] == free["description"]


def test_add_to_a_client_that_is_not_active(data_root):
    assert main(["add", "gamma", "1", "Meetings: old client"], today=TODAY) == 0
    assert time_rows(data_root)[-1]["client"] == "gamma"


@pytest.mark.parametrize(
    ("argv", "word"),
    [
        (["add", "nobody", "2", "text"], "nobody"),
        (["add", "acme", "2", "-c", "lunch", "pizza"], "lunch"),
        (["add", "acme", "abc", "text"], "abc"),
        (["add", "acme", "2", "text", "--date", "2026-13-01"], "2026-13-01"),
        (["add", "acme", "0", "text"], "zero"),
    ],
)
def test_add_bad_input_is_a_one_line_error(data_root, capsys, argv, word):
    assert main(argv, today=TODAY) == 1
    assert word in one_line_error(capsys, "add")
    assert len(time_rows(data_root)) == SAMPLE_ROWS


def test_add_without_data_root_is_an_error(capsys):
    assert main(["add", "acme", "2", "text"], today=TODAY) == 1
    assert "inv init" in one_line_error(capsys, "add")


def test_list_shows_unbilled_rows_only_by_default(data_root, capsys):
    assert main(["list"], today=TODAY) == 0
    out = capsys.readouterr().out
    assert UNBILLED_ID in out
    assert BILLED_ID not in out
    assert "Entries: 9." in out


def test_list_all_shows_billed_rows(data_root, capsys):
    assert main(["list", "--all"], today=TODAY) == 0
    out = capsys.readouterr().out
    assert UNBILLED_ID in out
    assert BILLED_ID in out
    assert "n7w4hq2c" in out
    assert "Entries: 13." in out


def test_list_client_and_dates(data_root, capsys):
    assert main(["list", "acme", "--from", "11/1/2026", "--to", "2026-11-10"], today=TODAY) == 0
    out = capsys.readouterr().out
    assert "b3c4d5e6" in out
    assert "f7g8h9j2" in out
    assert "Entries: 2. Hours: 5.5." in out

    assert main(["list", "gamma"], today=TODAY) == 0
    assert capsys.readouterr().out.strip() == "No entries."

    assert main(["list", "nobody"], today=TODAY) == 1
    assert "nobody" in one_line_error(capsys, "list")


def test_edit_changes_an_entry(data_root, capsys):
    argv = ["edit", UNBILLED_ID, "--hours", "1:30", "--text", "Discussion: changed"]
    assert main(argv, today=TODAY) == 0
    row = time_rows(data_root)[0]
    assert row["id"] == UNBILLED_ID
    assert row["hours"] == "1.5"
    assert row["description"] == "Discussions: changed."
    assert row["date"] == "2026-06-30"

    assert main(["edit", UNBILLED_ID, "-c", "meeting", "only this"], today=TODAY) == 0
    assert time_rows(data_root)[0]["description"] == "Meetings: only this."
    assert len(time_rows(data_root)) == SAMPLE_ROWS


def test_edit_moves_an_entry_to_another_year(data_root):
    assert main(["edit", UNBILLED_ID, "--date", "12/30/2025"], today=TODAY) == 0
    assert [row["id"] for row in time_rows(data_root, 2025)] == [UNBILLED_ID]
    assert UNBILLED_ID not in [row["id"] for row in time_rows(data_root)]


def test_edit_refuses_a_billed_entry(data_root, capsys):
    before = time_rows(data_root)
    assert main(["edit", BILLED_ID, "--hours", "1"], today=TODAY) == 1
    assert "billed" in one_line_error(capsys, "edit")
    assert time_rows(data_root) == before


def test_edit_with_no_change_and_unknown_id(data_root, capsys):
    assert main(["edit", UNBILLED_ID], today=TODAY) == 1
    one_line_error(capsys, "edit")
    assert main(["edit", "zzzzzzzz", "--hours", "1"], today=TODAY) == 1
    assert "zzzzzzzz" in one_line_error(capsys, "edit")


def test_rm_with_yes_removes_the_entry(data_root, capsys, monkeypatch):
    def no_input(prompt=""):
        raise AssertionError("inv rm --yes must not ask")

    monkeypatch.setattr("builtins.input", no_input)
    assert main(["rm", UNBILLED_ID, "--yes"], today=TODAY) == 0
    assert UNBILLED_ID not in [row["id"] for row in time_rows(data_root)]
    assert UNBILLED_ID in capsys.readouterr().out


@pytest.mark.parametrize(
    ("answer", "removed"), [("y", True), ("YES", True), ("n", False), ("", False)]
)
def test_rm_asks_for_confirmation(data_root, monkeypatch, answer, removed):
    prompts = []

    def fake_input(prompt=""):
        prompts.append(prompt)
        return answer

    monkeypatch.setattr("builtins.input", fake_input)
    assert main(["rm", UNBILLED_ID], today=TODAY) == 0
    assert len(prompts) == 1
    assert (UNBILLED_ID not in [row["id"] for row in time_rows(data_root)]) is removed


def test_rm_refuses_a_billed_entry(data_root, capsys, monkeypatch):
    def no_input(prompt=""):
        raise AssertionError("inv rm must refuse before it asks")

    monkeypatch.setattr("builtins.input", no_input)
    assert main(["rm", BILLED_ID], today=TODAY) == 1
    assert "billed" in one_line_error(capsys, "rm")
    assert main(["rm", BILLED_ID, "--yes"], today=TODAY) == 1
    assert len(time_rows(data_root)) == SAMPLE_ROWS


@pytest.mark.parametrize(
    "argv",
    [
        ["add", "acme", "2", "Meetings: locked"],
        ["edit", UNBILLED_ID, "--hours", "1"],
        ["rm", UNBILLED_ID, "--yes"],
    ],
)
def test_write_commands_need_force_when_another_host_has_the_lock(data_root, capsys, argv):
    lock = write_lock_of_other_host(data_root)
    before = time_rows(data_root)
    assert main(argv, today=TODAY) == 1
    error = one_line_error(capsys, argv[0])
    assert "other-host" in error
    assert "--force" in error
    assert time_rows(data_root) == before

    assert main([*argv, "--force"], today=TODAY) == 0
    assert "other-host" in capsys.readouterr().err
    assert time_rows(data_root) != before
    assert lock.exists()  # The CLI does not take or remove the lock of the other instance.


def test_list_continues_with_a_warning_when_another_host_has_the_lock(data_root, capsys):
    write_lock_of_other_host(data_root)
    assert main(["list"], today=TODAY) == 0
    captured = capsys.readouterr()
    assert "other-host" in captured.err
    assert UNBILLED_ID in captured.out


def test_an_old_lock_does_not_stop_a_write(data_root, capsys):
    write_lock_of_other_host(data_root, age=timedelta(hours=13))
    assert main(["add", "acme", "2", "Meetings: old lock"], today=TODAY) == 0
    assert capsys.readouterr().err == ""
    assert len(time_rows(data_root)) == SAMPLE_ROWS + 1


# --- inv invoice, invoices, sent, paid, void ----------------------------------

INVOICE_DAY = date(2026, 11, 25)
BETA_PDF = "Beta Agency/2026/2026-11-25 - BETA Invoice.pdf"
BETA_ENTRIES = ("k4m5n6p7", "q8r9s2t3", "u4v5w6x7", "c5d6e7f8")


def invoice_rows(data_root):
    return store.read_rows(data_root / "Invoicing" / "invoices.csv", INVOICES_HEADER)


def snapshot(data_root):
    return {
        path.relative_to(data_root).as_posix(): path.read_bytes()
        for path in sorted(data_root.rglob("*"))
        if path.is_file()
    }


def test_invoice_without_a_flag_prints_the_draft_summary(data_root, capsys):
    before = snapshot(data_root)
    assert main(["invoice", "beta"], today=INVOICE_DAY) == 0
    out = capsys.readouterr().out
    assert "Period: 2026-11-15 to 2026-11-25" in out
    assert "Number: 3" in out
    assert "Date: 2026-11-25" in out
    assert "Lines: 3" in out
    assert "Hours: 9.0" in out
    assert "Amount: $1,620.00" in out
    assert "Expected pay date: 2026-12-05" in out
    assert snapshot(data_root) == before


def test_invoice_options_set_the_period_the_date_and_the_number(data_root, capsys):
    argv = ["invoice", "beta", "--start", "11/17/2026", "--end", "2026-11-24"]
    argv += ["--date", "11/30/2026", "--number", "12"]
    assert main(argv, today=INVOICE_DAY) == 0
    out = capsys.readouterr().out
    assert "Period: 2026-11-17 to 2026-11-24" in out
    assert "Number: 12" in out
    assert "Date: 2026-11-30" in out
    assert "Lines: 2" in out
    assert "Hours: 6.0" in out
    assert "Amount: $1,080.00" in out
    assert "Expected pay date" not in out


def test_invoice_finalize_then_list_sent_paid_and_void(data_root, capsys):
    assert main(["invoice", "beta", "--finalize"], today=INVOICE_DAY) == 0
    out = capsys.readouterr().out
    assert f"Saved {BETA_PDF}" in out
    assert (data_root / BETA_PDF).is_file()
    row = invoice_rows(data_root)[-1]
    assert (row["client"], row["number"], row["status"], row["source"]) == (
        "beta",
        "3",
        "final",
        "app",
    )
    assert (row["sent_date"], row["paid_date"], row["amount"]) == ("2026-11-25", "", "1620.00")
    stamps = {r["id"]: r["invoice_id"] for r in time_rows(data_root) if r["id"] in BETA_ENTRIES}
    assert stamps == dict.fromkeys(BETA_ENTRIES, row["invoice_id"])

    # The same date gives the same file name. So a second invoice is refused.
    assert main(["add", "beta", "1", "Meetings: one more", "--date", "11/25/2026"]) == 0
    capsys.readouterr()
    assert main(["invoice", "beta", "--finalize"], today=INVOICE_DAY) == 1
    assert "already exists" in one_line_error(capsys, "invoice")
    assert len(invoice_rows(data_root)) == 3

    assert main(["invoices", "beta", "--unpaid"], today=INVOICE_DAY) == 0
    out = capsys.readouterr().out
    assert row["invoice_id"] in out
    assert "p3x8km5d" in out
    assert "n7w4hq2c" not in out
    assert "Invoices: 2." in out

    assert main(["paid", "3", "--date", "12/11/2026"], today=INVOICE_DAY) == 0
    assert main(["sent", row["invoice_id"]], today=date(2026, 11, 26)) == 0
    capsys.readouterr()
    changed = invoice_rows(data_root)[-1]
    assert (changed["sent_date"], changed["paid_date"]) == ("2026-11-26", "2026-12-11")

    assert main(["void", "3"], today=INVOICE_DAY) == 1
    assert "--yes" in one_line_error(capsys, "void")
    assert invoice_rows(data_root)[-1]["status"] == "final"

    assert main(["void", "3", "--yes"], today=INVOICE_DAY) == 0
    assert row["invoice_id"] in capsys.readouterr().out
    assert invoice_rows(data_root)[-1]["status"] == "void"
    assert not (data_root / BETA_PDF).exists()
    assert (data_root / BETA_PDF.replace(".pdf", " - VOID.pdf")).is_file()
    assert all(r["invoice_id"] == "" for r in time_rows(data_root) if r["id"] in BETA_ENTRIES)

    assert main(["invoices"], today=INVOICE_DAY) == 0
    out = capsys.readouterr().out
    assert "void" in out
    assert "Invoices: 3." in out


def test_invoice_preview_changes_no_data(data_root, capsys, monkeypatch, tmp_path_factory):
    import tempfile

    from dullroar_invoicing import openfile

    temporary = tmp_path_factory.mktemp("temporary")
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    opened = []
    monkeypatch.setattr(openfile, "open_path", lambda path, **kwargs: opened.append(path))
    before = snapshot(data_root)

    assert main(["invoice", "beta", "--preview"], today=INVOICE_DAY) == 0

    path = temporary / "dullroar_invoicing" / "2026-11-25 - BETA Invoice.pdf"
    assert path.is_file()
    assert opened == [path]
    assert str(path) in capsys.readouterr().out
    assert snapshot(data_root) == before


def test_client_option_removes_the_doubt_when_two_clients_share_a_number(data_root, capsys):
    assert main(["invoice", "acme", "--finalize"], today=INVOICE_DAY) == 0
    assert "Acme Example/2026/2026-11-25 - ACME Invoice.pdf" in capsys.readouterr().out
    acme = invoice_rows(data_root)[-1]
    assert (acme["number"], acme["period_start"], acme["period_end"]) == (
        "1",
        "2026-06-01",
        "2026-06-30",
    )

    assert main(["paid", "1"], today=INVOICE_DAY) == 1
    assert "--client" in one_line_error(capsys, "paid")
    assert invoice_rows(data_root)[-1]["paid_date"] == ""

    assert main(["paid", "1", "--client", "acme"], today=INVOICE_DAY) == 0
    assert invoice_rows(data_root)[-1]["paid_date"] == "2026-11-25"
    assert invoice_rows(data_root)[0]["paid_date"] == "2026-09-04"


@pytest.mark.parametrize(
    ("argv", "word"),
    [
        (["invoice", "nobody"], "nobody"),
        (["invoice", "gamma"], "no unbilled"),
        (["invoice", "beta", "--number", "2"], "already exists"),
        (["invoice", "beta", "--number", "abc"], "abc"),
        (["invoice", "beta", "--date", "13/45"], "13/45"),
        (["invoice", "beta", "--start", "11/25/2026", "--end", "11/15/2026"], "is after"),
        (["invoices", "nobody"], "nobody"),
        (["sent", "9"], "number 9"),
        (["paid", "zzzzzzzz"], "zzzzzzzz"),
        (["void", "1", "--client", "acme", "--yes"], "acme"),
    ],
)
def test_invoice_commands_bad_input_is_a_one_line_error(data_root, capsys, argv, word):
    before = snapshot(data_root)
    assert main(argv, today=INVOICE_DAY) == 1
    assert word in one_line_error(capsys, argv[0])
    assert snapshot(data_root) == before


@pytest.mark.parametrize(
    "argv",
    [
        ["invoice", "beta", "--finalize"],
        ["sent", "2"],
        ["paid", "2"],
        ["void", "2", "--yes"],
    ],
)
def test_invoice_writes_need_force_when_another_host_has_the_lock(data_root, capsys, argv):
    write_lock_of_other_host(data_root)
    before = snapshot(data_root)
    assert main(argv, today=INVOICE_DAY) == 1
    error = one_line_error(capsys, argv[0])
    assert "other-host" in error
    assert "--force" in error
    assert snapshot(data_root) == before

    assert main([*argv, "--force"], today=INVOICE_DAY) == 0
    assert "other-host" in capsys.readouterr().err
    assert snapshot(data_root) != before


def test_invoice_reads_continue_with_a_warning_when_another_host_has_the_lock(data_root, capsys):
    write_lock_of_other_host(data_root)
    assert main(["invoice", "beta"], today=INVOICE_DAY) == 0
    assert main(["invoices"], today=INVOICE_DAY) == 0
    captured = capsys.readouterr()
    assert "other-host" in captured.err
    assert "Amount: $1,620.00" in captured.out
