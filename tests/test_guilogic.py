"""Tests for `guilogic.py` (the decisions of the GUI) and the import of `gui.py`."""

import dataclasses
import importlib
import shutil
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from dullroar_invoicing import guilogic, settings, store, timeentries
from dullroar_invoicing.settings import INVOICES_HEADER, TIME_HEADER
from dullroar_invoicing.timeentries import TimeEntryError


@pytest.fixture
def config(data_root):
    return guilogic.load(data_root)


def _texts(rows):
    return [row.values() for row in rows]


# --- clients ---


def test_active_clients_are_in_config_order(config):
    assert guilogic.active_clients(config) == ["acme", "beta"]


@pytest.mark.parametrize(
    ("last", "expected"),
    [("beta", "beta"), (None, "acme"), ("gamma", "acme"), ("unknown", "acme")],
)
def test_start_client_is_the_last_one_if_active(config, last, expected):
    assert guilogic.start_client(config, last) == expected


def test_start_client_needs_an_active_client(data_root):
    path = data_root / "Invoicing" / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("active: true", "active: false"))
    with pytest.raises(guilogic.GuiError, match="no active client"):
        guilogic.start_client(guilogic.load(data_root), None)


# --- date step ---


@pytest.mark.parametrize(
    ("text", "days", "expected"),
    [
        ("2026-11-25", 1, "2026-11-26"),
        ("2026-11-25", -1, "2026-11-24"),
        ("2026-12-31", 1, "2027-01-01"),
        ("2026-03-01", -1, "2026-02-28"),
        ("11/3", 1, "2026-11-04"),
        ("today", -1, "2026-11-24"),
        ("yesterday", 1, "2026-11-25"),
        ("-3", -1, "2026-11-21"),
    ],
)
def test_step_date(today, text, days, expected):
    assert guilogic.step_date(text, days, today) == expected


@pytest.mark.parametrize("text", ["", "2026", "2026-11", "-", "soon", "2026-02-30"])
def test_step_date_is_none_without_a_full_date(today, text):
    assert guilogic.step_date(text, -1, today) is None


def test_step_date_stops_at_the_last_date(today):
    assert guilogic.step_date("9999-12-31", 1, today) == "9999-12-31"


# --- list rows and footer ---


def test_entry_rows_acme(data_root, today):
    rows = guilogic.entry_rows(data_root, "acme", today)
    assert _texts(rows) == [
        ("2026-06-30", "3.0", "$510.00", "Meetings: Sample kickoff. Analyses: Sample table A."),
        ("2026-07-01", "2.5", "$475.00", "Discussions: Sample load plan."),
        ("2026-11-03", "4.0", "$760.00", "Analyses: Sample report B."),
        ("2026-11-10", "1.5", "$285.00", "Meetings: Sample status."),
        (
            "2026-11-18",
            "2.0",
            "$380.00",
            "Discussions: Sample schedule. Analyses: Sample table D.",
        ),
    ]
    assert rows[0].id == "a2b3c4d5"
    assert rows[0].amount == Decimal("510.00")


def test_entry_rows_do_not_have_billed_entries(data_root, today):
    rows = guilogic.entry_rows(data_root, "beta", today)
    assert [row.id for row in rows] == ["k4m5n6p7", "q8r9s2t3", "u4v5w6x7", "c5d6e7f8"]
    assert [row.date for row in rows][1:3] == [date(2026, 11, 17), date(2026, 11, 17)]


def test_entry_rows_unknown_client(data_root, today):
    with pytest.raises(TimeEntryError, match="Unknown client"):
        guilogic.entry_rows(data_root, "nobody", today)


def test_entry_without_a_rate_has_no_amount(data_root, today):
    timeentries.add_entry(data_root, "beta", date(2026, 7, 1), Decimal("2"), "Meetings: Early.")
    rows = guilogic.entry_rows(data_root, "beta", today)
    assert rows[0].amount is None
    assert rows[0].values() == ("2026-07-01", "2.0", "", "Meetings: Early.")
    assert guilogic.footer_text(rows) == "Unbilled: 11.0 h · $1,620.00 (1 without a rate)"


def test_footer_text(data_root, today):
    acme = guilogic.entry_rows(data_root, "acme", today)
    beta = guilogic.entry_rows(data_root, "beta", today)
    assert guilogic.footer_text(acme) == "Unbilled: 13.0 h · $2,410.00"
    assert guilogic.footer_text(beta) == "Unbilled: 9.0 h · $1,620.00"


def test_footer_text_of_the_spec():
    rows = [
        guilogic.EntryRow("a", date(2026, 11, 2), Decimal("10"), Decimal("1900.00"), ""),
        guilogic.EntryRow("b", date(2026, 11, 3), Decimal("2.5"), Decimal("475.00"), ""),
    ]
    assert guilogic.footer_text(rows) == "Unbilled: 12.5 h · $2,375.00"


def test_footer_text_no_rows():
    assert guilogic.footer_text([]) == "Unbilled: 0.0 h · $0.00"


def test_format_money():
    assert guilogic.format_money(Decimal("2375.0")) == "$2,375.00"
    assert guilogic.format_money(Decimal("0.005")) == "$0.01"


def test_columns_have_headings():
    assert guilogic.COLUMNS == ("date", "hours", "amount", "description")
    assert [guilogic.HEADINGS[column] for column in guilogic.COLUMNS] == [
        "Date",
        "Hours",
        "Amount",
        "Description",
    ]


# --- descriptions and boxes ---


def test_build_description_is_in_config_order(config):
    boxes = {"Analyses": "ADO 1234", "Meetings": " standup. ", "Discussions": ""}
    text = guilogic.build_description(boxes, config.categories)
    assert text == "Meetings: standup. Analyses: ADO 1234."


def test_build_description_keeps_end_marks_and_leftover(config):
    boxes = {"Discussions": "Why?"}
    assert guilogic.build_description(boxes, config.categories, "Note") == "Note Discussions: Why?"


def test_build_description_empty_boxes(config):
    assert guilogic.build_description({"Meetings": "  "}, config.categories) == ""


def test_build_description_unknown_category(config):
    with pytest.raises(guilogic.GuiError, match="Unknown category 'Travel'"):
        guilogic.build_description({"Travel": "x"}, config.categories)


def test_fill_boxes(config):
    boxes, leftover = guilogic.fill_boxes(
        "Meetings: Sample standup. Discussions: Sample backlog.", config.categories
    )
    assert boxes == {"Meetings": "Sample standup", "Discussions": "Sample backlog", "Analyses": ""}
    assert list(boxes) == ["Meetings", "Discussions", "Analyses"]
    assert leftover == ""


def test_fill_boxes_with_leftover_and_repeated_label(config):
    boxes, leftover = guilogic.fill_boxes("Old note. Meeting: a. Meetings: b.", config.categories)
    assert boxes == {"Meetings": "a; b", "Discussions": "", "Analyses": ""}
    assert leftover == "Old note."


def test_boxes_round_trip_for_all_sample_entries(data_root, config):
    for entry in timeentries.list_entries(data_root, include_billed=True):
        boxes, leftover = guilogic.fill_boxes(entry.description, config.categories)
        assert guilogic.build_description(boxes, config.categories, leftover) == entry.description


# --- add ---


def test_add_entry(data_root, config, today):
    boxes = {"Analyses": "ADO 1", "Meetings": "standup"}
    entry = guilogic.add_entry(data_root, config, "beta", "11/24", "2:30", boxes, today)
    assert entry.date == date(2026, 11, 24)
    assert entry.hours == Decimal("2.50")
    assert entry.description == "Meetings: standup. Analyses: ADO 1."
    rows = guilogic.entry_rows(data_root, "beta", today)
    assert rows[-1].id == entry.id
    assert rows[-1].amount == Decimal("450.00")
    assert rows[-1].values()[3] == "Meetings: standup. Analyses: ADO 1."
    assert guilogic.footer_text(rows) == "Unbilled: 11.5 h · $2,070.00"


@pytest.mark.parametrize(
    ("date_text", "hours_text", "error", "match"),
    [
        ("today", "", guilogic.GuiError, "Type the hours first"),
        ("today", "abc", ValueError, "Not a valid number of hours"),
        ("today", "0", TimeEntryError, "more than zero"),
        ("13/45", "2", ValueError, "Not a valid date"),
    ],
)
def test_add_entry_errors_change_nothing(
    data_root, config, today, date_text, hours_text, error, match
):
    before = guilogic.entry_rows(data_root, "acme", today)
    with pytest.raises(error, match=match) as caught:
        guilogic.add_entry(data_root, config, "acme", date_text, hours_text, {}, today)
    assert isinstance(caught.value, guilogic.ERRORS)
    assert guilogic.entry_rows(data_root, "acme", today) == before


# --- edit ---


def test_edit_form(data_root, config):
    form = guilogic.edit_form(data_root, "c5d6e7f8", config)
    assert form == guilogic.EditForm(
        id="c5d6e7f8",
        client="beta",
        date="2026-11-24",
        hours="2.5",
        boxes={"Meetings": "Sample standup", "Discussions": "Sample backlog", "Analyses": ""},
        leftover="",
    )


def test_edit_form_refuses_a_billed_entry(data_root, config):
    with pytest.raises(TimeEntryError, match="billed on the invoice 'n7w4hq2c'"):
        guilogic.edit_form(data_root, "j2k3m4n5", config)


def test_edit_form_unknown_id(data_root, config):
    with pytest.raises(TimeEntryError, match="no time entry"):
        guilogic.edit_form(data_root, "zzzzzzzz", config)


def test_edit_clients(data_root, config):
    form = guilogic.edit_form(data_root, "c5d6e7f8", config)
    assert guilogic.edit_clients(config, form) == ["acme", "beta"]
    entry = timeentries.add_entry(data_root, "gamma", date(2026, 11, 2), Decimal("1"))
    form = guilogic.edit_form(data_root, entry.id, config)
    assert guilogic.edit_clients(config, form) == ["gamma", "acme", "beta"]


def test_save_entry(data_root, config, today):
    form = guilogic.edit_form(data_root, "c5d6e7f8", config)
    boxes = {**form.boxes, "Discussions": "", "Analyses": "Sample ticket 1005"}
    saved = guilogic.save_entry(data_root, config, form, "acme", "11/23", "3", boxes, today)
    assert saved == timeentries.get_entry(data_root, "c5d6e7f8")
    assert saved.client == "acme"
    assert saved.date == date(2026, 11, 23)
    assert saved.hours == Decimal("3.00")
    assert saved.description == "Meetings: Sample standup. Analyses: Sample ticket 1005."
    assert "c5d6e7f8" not in [row.id for row in guilogic.entry_rows(data_root, "beta", today)]
    assert guilogic.entry_rows(data_root, "acme", today)[-1].amount == Decimal("570.00")


def test_save_entry_without_a_change_keeps_the_entry(data_root, config, today):
    old = timeentries.get_entry(data_root, "u4v5w6x7")
    form = guilogic.edit_form(data_root, old.id, config)
    saved = guilogic.save_entry(
        data_root, config, form, form.client, form.date, form.hours, form.boxes, today
    )
    assert saved == old


def test_save_entry_keeps_leftover_and_can_clear_the_boxes(data_root, config, today):
    entry = timeentries.add_entry(
        data_root, "acme", date(2026, 11, 20), Decimal("1"), "Old note. Meetings: a."
    )
    form = guilogic.edit_form(data_root, entry.id, config)
    assert form.leftover == "Old note."
    saved = guilogic.save_entry(
        data_root, config, form, "acme", form.date, form.hours, {"Meetings": ""}, today
    )
    assert saved.description == "Old note."


def test_save_entry_error_changes_nothing(data_root, config, today):
    old = timeentries.get_entry(data_root, "c5d6e7f8")
    form = guilogic.edit_form(data_root, old.id, config)
    with pytest.raises(ValueError, match="Not a valid number of hours"):
        guilogic.save_entry(data_root, config, form, "beta", form.date, "x", form.boxes, today)
    assert timeentries.get_entry(data_root, old.id) == old


# --- delete ---


def test_delete_question(data_root, today):
    row = guilogic.entry_rows(data_root, "beta", today)[0]
    question = "Remove the entry of 2026-11-16 (3.0 h)?\n\nAnalyses: Sample ticket 1003."
    assert guilogic.delete_question(row) == question
    empty = guilogic.EntryRow("a", date(2026, 11, 2), Decimal("1"), None, "")
    assert guilogic.delete_question(empty) == "Remove the entry of 2026-11-02 (1.0 h)?"


def test_delete_entry(data_root, today):
    removed = guilogic.delete_entry(data_root, "k4m5n6p7")
    assert removed.id == "k4m5n6p7"
    rows = guilogic.entry_rows(data_root, "beta", today)
    assert [row.id for row in rows] == ["q8r9s2t3", "u4v5w6x7", "c5d6e7f8"]


def test_delete_entry_refuses_a_billed_entry(data_root):
    with pytest.raises(TimeEntryError, match="Cannot remove"):
        guilogic.delete_entry(data_root, "j2k3m4n5")


# --- folder and messages ---


def test_pdf_folder(data_root, config):
    with pytest.raises(guilogic.GuiError, match="does not exist"):
        guilogic.pdf_folder(data_root, config, "acme")
    folder = data_root / "Acme Example"
    folder.mkdir()
    assert guilogic.pdf_folder(data_root, config, "acme") == folder
    with pytest.raises(guilogic.GuiError, match="Unknown client"):
        guilogic.pdf_folder(data_root, config, "nobody")


def test_message_is_one_line():
    assert guilogic.message(ValueError("first\n  second")) == "first second"
    assert guilogic.message(OSError()) == "OSError"


# --- invoice dialog ---


def _build(data_root, config, form, today, **changes):
    texts = {"start": form.start, "end": form.end, "number": form.number, "date": form.date}
    texts.update(changes)
    return guilogic.build_invoice(
        data_root,
        config,
        form.client,
        texts["start"],
        texts["end"],
        texts["number"],
        texts["date"],
        today,
    )


def test_invoice_defaults_acme(data_root, config, today):
    assert guilogic.invoice_defaults(data_root, config, "acme", today) == guilogic.InvoiceForm(
        client="acme",
        start="2026-06-01",
        end="2026-06-30",
        number="1",
        date="2026-11-25",
        expected_pay_date="",
    )


def test_invoice_defaults_beta(data_root, config, today):
    assert guilogic.invoice_defaults(data_root, config, "beta", today) == guilogic.InvoiceForm(
        client="beta",
        start="2026-11-15",
        end="2026-11-25",
        number="3",
        date="2026-11-25",
        expected_pay_date="2026-12-05",
    )


def test_invoice_defaults_unknown_client(data_root, config, today):
    with pytest.raises(guilogic.GuiError, match="Unknown client 'nobody'"):
        guilogic.invoice_defaults(data_root, config, "nobody", today)


def test_build_invoice_and_live_summary(data_root, config, today):
    form = guilogic.invoice_defaults(data_root, config, "beta", today)
    draft = _build(data_root, config, form, today)
    assert (draft.client, draft.number, draft.invoice_date) == ("beta", 3, today)
    assert guilogic.summary_text(draft) == "Lines: 3 · Hours: 9.0 · Amount: $1,620.00"
    rows = guilogic.line_rows(draft)
    assert [row[:3] for row in rows] == [
        ("2026-11-16", "3.0", "$540.00"),
        ("2026-11-17", "3.5", "$630.00"),
        ("2026-11-24", "2.5", "$450.00"),
    ]
    assert rows[0][3] == "Analyses: Sample ticket 1003."


def test_build_invoice_uses_the_changed_boxes(data_root, config, today):
    form = guilogic.invoice_defaults(data_root, config, "beta", today)
    draft = _build(
        data_root, config, form, today, start="11/17", end="today", number="12", date="11/30"
    )
    assert (draft.period_start, draft.period_end) == (date(2026, 11, 17), today)
    assert (draft.number, draft.invoice_date) == (12, date(2026, 11, 30))
    assert guilogic.summary_text(draft) == "Lines: 2 · Hours: 6.0 · Amount: $1,080.00"
    assert _build(data_root, config, form, today, number=" ").number == 3


@pytest.mark.parametrize(
    ("changes", "error", "match"),
    [
        ({"start": ""}, ValueError, "Not a valid date"),
        ({"end": "soon"}, ValueError, "Not a valid date"),
        ({"date": "13/45"}, ValueError, "Not a valid date"),
        ({"number": "x"}, ValueError, "Not a valid invoice number"),
        ({"number": "-1"}, ValueError, "Not a valid invoice number"),
        ({"number": "2"}, guilogic.InvoiceError, "already exists"),
        ({"start": "2026-11-26", "end": "2026-11-20"}, guilogic.InvoiceError, "is after"),
        ({"start": "2026-01-01", "end": "2026-01-02"}, guilogic.InvoiceError, "no unbilled"),
    ],
)
def test_build_invoice_errors_are_shown(data_root, config, today, changes, error, match):
    form = guilogic.invoice_defaults(data_root, config, "beta", today)
    with pytest.raises(error, match=match) as caught:
        _build(data_root, config, form, today, **changes)
    assert isinstance(caught.value, guilogic.ERRORS)


def test_preview_invoice_changes_no_data(data_root, config, today, tmp_path_factory, monkeypatch):
    temp = tmp_path_factory.mktemp("temp")
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    before = _tree(data_root)
    form = guilogic.invoice_defaults(data_root, config, "beta", today)
    draft = _build(data_root, config, form, today)
    opened = []
    path = guilogic.preview_invoice(config, draft, opener=opened.append)
    assert path.name == "2026-11-25 - BETA Invoice.pdf"
    assert path.is_file()
    assert temp in path.parents
    assert opened == [str(path)]
    assert _tree(data_root) == before


def _tree(root):
    """Return the files below `root`: relative name -> text, or the size for a PDF."""
    found = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            name = path.relative_to(root).as_posix()
            pdf = path.suffix == ".pdf"
            found[name] = path.stat().st_size if pdf else path.read_text(encoding="utf-8")
    return found


def _pdf_text(path):
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


@pytest.mark.parametrize("client", ["beta", "acme"])
def test_finalize_gives_the_same_files_as_the_cli(
    data_root, config, today, client, tmp_path_factory, monkeypatch
):
    from dullroar_invoicing import settings
    from dullroar_invoicing.cli import main

    cli_root = tmp_path_factory.mktemp("cli-data")
    shutil.copytree(data_root, cli_root, dirs_exist_ok=True)

    form = guilogic.invoice_defaults(data_root, config, client, today)
    final = guilogic.finalize_invoice(data_root, config, _build(data_root, config, form, today))
    assert guilogic.saved_text(final) == f"Saved {today.isoformat()} - {form_label(client)}"
    assert guilogic.invoice_pdf(data_root, final) == data_root / final.pdf_path

    monkeypatch.setenv(settings.ENV_DATA_ROOT, str(cli_root))
    assert main(["invoice", client, "--finalize"], today=today) == 0
    cli_id = guilogic.invoice_rows(cli_root, client)[-1].id
    assert cli_id != final.invoice_id

    gui_files = _tree(data_root)
    cli_files = _tree(cli_root)
    assert sorted(gui_files) == sorted(cli_files)
    assert final.pdf_path in gui_files
    for name, content in gui_files.items():
        if name.endswith(".pdf"):
            continue
        assert content == cli_files[name].replace(cli_id, final.invoice_id), name
    assert _pdf_text(data_root / final.pdf_path) == _pdf_text(cli_root / final.pdf_path)


def form_label(client):
    return {"beta": "BETA Invoice.pdf", "acme": "ACME Invoice.pdf"}[client]


def test_finalize_takes_the_entries_out_of_the_main_list(data_root, config, today):
    form = guilogic.invoice_defaults(data_root, config, "beta", today)
    guilogic.finalize_invoice(data_root, config, _build(data_root, config, form, today))
    assert guilogic.entry_rows(data_root, "beta", today) == []
    again = guilogic.invoice_defaults(data_root, config, "beta", today)
    assert again.number == "4"
    with pytest.raises(guilogic.InvoiceError, match="no unbilled"):
        _build(data_root, config, again, today)


def test_invoice_pdf_must_exist(data_root):
    row = guilogic.invoice_rows(data_root, "beta")[0]
    with pytest.raises(guilogic.GuiError, match="does not exist"):
        guilogic.invoice_pdf(data_root, row)
    with pytest.raises(guilogic.GuiError, match="no PDF file"):
        guilogic.invoice_pdf(data_root, dataclasses.replace(row, pdf_path=""))


# --- invoices window ---


def test_invoice_rows(data_root):
    rows = guilogic.invoice_rows(data_root)
    assert _texts(rows) == [
        (
            "beta",
            "1",
            "2026-08-22",
            "2026-08-09 to 2026-08-22",
            "5.5",
            "$990.00",
            "2026-08-22",
            "2026-09-04",
            "final",
        ),
        (
            "beta",
            "2",
            "2026-09-05",
            "2026-08-23 to 2026-09-05",
            "6.0",
            "$1,080.00",
            "2026-09-05",
            "",
            "final",
        ),
    ]
    assert [row.id for row in rows] == ["n7w4hq2c", "p3x8km5d"]
    assert len(rows[0].values()) == len(guilogic.INVOICE_COLUMNS)
    assert set(guilogic.INVOICE_HEADINGS) == set(guilogic.INVOICE_COLUMNS)


def test_invoice_rows_unpaid_filter(data_root, today):
    assert [row.id for row in guilogic.invoice_rows(data_root, unpaid_only=True)] == ["p3x8km5d"]
    guilogic.mark_invoice_paid(data_root, "p3x8km5d", today)
    assert guilogic.invoice_rows(data_root, unpaid_only=True) == []
    assert len(guilogic.invoice_rows(data_root)) == 2


def test_invoice_rows_client_filter(data_root, config, today):
    assert guilogic.filter_clients(config) == ["All", "acme", "beta", "gamma"]
    assert guilogic.invoice_rows(data_root, "acme") == []
    assert len(guilogic.invoice_rows(data_root, "beta")) == 2
    form = guilogic.invoice_defaults(data_root, config, "acme", today)
    final = guilogic.finalize_invoice(data_root, config, _build(data_root, config, form, today))
    assert [row.id for row in guilogic.invoice_rows(data_root, "acme")] == [final.invoice_id]
    assert len(guilogic.invoice_rows(data_root, guilogic.ALL_CLIENTS)) == 3
    unpaid = guilogic.invoice_rows(data_root, "acme", unpaid_only=True)
    assert [row.id for row in unpaid] == [final.invoice_id]


def test_mark_sent_and_paid(data_root, today):
    guilogic.mark_invoice_sent(data_root, "p3x8km5d", today)
    guilogic.mark_invoice_paid(data_root, "p3x8km5d", date(2026, 11, 26))
    row = guilogic.invoice_rows(data_root)[1]
    assert (row.sent_date, row.paid_date) == (today, date(2026, 11, 26))
    assert row.values()[6:8] == ("2026-11-25", "2026-11-26")


def test_void_invoice(data_root, config, today):
    form = guilogic.invoice_defaults(data_root, config, "beta", today)
    final = guilogic.finalize_invoice(data_root, config, _build(data_root, config, form, today))
    row = guilogic.invoice_rows(data_root, "beta")[-1]
    question = guilogic.void_question(row)
    assert question.startswith("Void the invoice (beta, number 3, 2026-11-25)?")
    guilogic.void_invoice(data_root, final.invoice_id)
    row = guilogic.invoice_rows(data_root, "beta")[-1]
    assert row.status == "void"
    assert row.pdf_path.endswith("2026-11-25 - BETA Invoice - VOID.pdf")
    assert guilogic.invoice_pdf(data_root, row).is_file()
    assert row.id not in [r.id for r in guilogic.invoice_rows(data_root, unpaid_only=True)]
    assert len(guilogic.entry_rows(data_root, "beta", today)) == 4
    for action in (guilogic.mark_invoice_sent, guilogic.mark_invoice_paid):
        with pytest.raises(guilogic.InvoiceError, match="is void"):
            action(data_root, row.id, today)
    with pytest.raises(guilogic.InvoiceError, match="void already"):
        guilogic.void_invoice(data_root, row.id)


# --- start-up ---

# `pay_periods.csv` of the sample data ends 2026-12-12.
NOW = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
HOST = "this-host"


@pytest.fixture
def no_backup_module(monkeypatch):
    monkeypatch.setattr(guilogic, "_backup_module", lambda: None)


def _startup(root, now=NOW, **options):
    options.setdefault("hostname", HOST)
    options.setdefault("pid", 42)
    return guilogic.startup({"data_root": str(root)}, now, **options)


def _codes(plan):
    return [finding.code for finding in plan.findings]


def _lock_file(root):
    return root / "Invoicing" / ".lock"


def _write_lock(root, host="other-host", pid=1, age=timedelta(minutes=5)):
    started = (NOW - age).isoformat()
    text = f"host: {host}\npid: {pid}\nstarted: '{started}'\n"
    _lock_file(root).write_text(text, encoding="utf-8")


def _add_time_row(root, **values):
    row = {
        "id": "zz22zz22",
        "date": "2026-09-15",
        "client": "beta",
        "hours": "1.0",
        "description": "Meetings: Sample extra.",
        "invoice_id": "",
    }
    row.update(values)
    store.append_rows(root / "Invoicing" / "time" / "2026.csv", TIME_HEADER, [row])


def test_startup_with_clean_data(data_root, no_backup_module):
    plan = _startup(data_root)
    assert plan.data_root == data_root
    assert not plan.needs_data_root
    assert plan.lock.acquired
    assert plan.lock_question == ""
    assert plan.findings == ()
    assert plan.banner == ""
    assert plan.backup_due is False
    holder = store.read_lock(data_root / "Invoicing")
    assert (holder.host, holder.pid, holder.started) == (HOST, 42, NOW)


def test_startup_without_a_data_root(tmp_path, no_backup_module):
    for saved in ({}, {"data_root": ""}, {"data_root": str(tmp_path / "absent")}):
        plan = guilogic.startup(saved, NOW)
        assert plan.needs_data_root
        assert plan.data_root is None
        assert plan.lock is None
        assert _codes(plan) == ["data-root"]
        assert (plan.lock_question, plan.banner, plan.backup_due) == ("", "", False)
    # A folder without `Invoicing/` is not a data root. The start-up makes no file in it.
    plan = guilogic.startup({"data_root": str(tmp_path)}, NOW)
    assert plan.needs_data_root
    assert list(tmp_path.iterdir()) == []


def test_startup_uses_the_environment_before_the_settings(data_root, tmp_path, no_backup_module):
    plan = guilogic.startup({"data_root": str(tmp_path / "absent")}, NOW, hostname=HOST, pid=42)
    assert plan.data_root == data_root  # The fixture sets the environment variable.
    assert guilogic.saved_data_root({}) == data_root


def test_startup_with_a_live_lock_of_another_host(data_root, no_backup_module):
    _write_lock(data_root)
    before = _lock_file(data_root).read_text(encoding="utf-8")
    plan = _startup(data_root)
    assert plan.data_root == data_root
    assert not plan.lock.acquired
    assert plan.lock.holder.host == "other-host"
    assert plan.lock_question == (
        "Invoicing is open on other-host since 2026-10-01 11:55 UTC. Edits on two laptops "
        "at once can create OneDrive conflict copies. Continue anyway?"
    )
    assert _lock_file(data_root).read_text(encoding="utf-8") == before  # Not taken.
    assert plan.findings == ()  # The lock is not a banner item. It has its own dialog.

    result = guilogic.force_lock(data_root, NOW, hostname=HOST, pid=42)  # "Continue anyway".
    assert result.acquired
    assert store.read_lock(data_root / "Invoicing").host == HOST


def test_startup_takes_a_lock_that_does_not_count(data_root, no_backup_module):
    _write_lock(data_root, age=timedelta(hours=13))  # Old.
    assert _startup(data_root).lock.took_over
    _write_lock(data_root, host=HOST, pid=7)  # This host, and the process is not alive.
    plan = _startup(data_root, pid_alive=lambda _pid: False)
    assert plan.lock.took_over
    assert plan.lock_question == ""
    _write_lock(data_root, host=HOST, pid=7)  # This host, and the process is alive.
    plan = _startup(data_root, pid_alive=lambda _pid: True)
    assert not plan.lock.acquired
    assert plan.lock_question.endswith("Continue anyway?")


def test_startup_with_conflict_copies(data_root, no_backup_module):
    base = data_root / "Invoicing"
    store.atomic_write_csv(base / "time" / "2026-OTHERHOST.csv", TIME_HEADER, [])
    store.atomic_write_csv(base / "invoices (1).csv", INVOICES_HEADER, [])
    plan = _startup(data_root)
    assert _codes(plan) == ["conflict-copy", "conflict-copy"]
    lines = plan.banner.splitlines()
    assert len(lines) == 2
    assert "invoices (1).csv" in lines[0]
    assert "time/2026-OTHERHOST.csv" in lines[1]
    assert plan.lock.acquired  # The banner does not stop the start-up.


def test_startup_with_a_short_pay_periods_file(data_root, no_backup_module):
    assert _codes(_startup(data_root, datetime(2026, 11, 12, 9, 0, tzinfo=UTC))) == []  # 30 days.
    plan = _startup(data_root, datetime(2026, 11, 13, 9, 0, tzinfo=UTC))  # 29 days.
    assert _codes(plan) == ["pay-periods"]
    assert plan.banner == "pay_periods.csv ends 2026-12-12; add next year's pay schedule"


def test_startup_with_entries_without_a_rate(data_root, no_backup_module):
    _add_time_row(data_root, id="aa22aa22", date="2026-07-31")  # Before the first rate.
    _add_time_row(data_root, id="bb22bb22", invoice_id="qq99qq99")  # Not a quick check.
    plan = _startup(data_root)
    assert _codes(plan) == ["no-rate"]
    assert "aa22aa22" in plan.banner
    assert "bb22bb22" not in plan.banner


def test_startup_accepts_a_time_without_a_zone(data_root, no_backup_module):
    plan = _startup(data_root, datetime(2026, 10, 1, 12, 0))
    assert plan.lock.acquired
    assert store.read_lock(data_root / "Invoicing").started.tzinfo is not None


def test_backup_is_skipped_without_the_module(data_root, no_backup_module):
    assert guilogic.backup_due(data_root, NOW) is False
    assert guilogic.run_backup(data_root, NOW) is None


@pytest.mark.parametrize(
    ("age", "due"),
    [
        (None, True),  # No backup.
        (timedelta(days=8), True),
        (timedelta(days=7, seconds=1), True),
        (timedelta(days=7), False),
        (timedelta(hours=1), False),
    ],
)
def test_backup_is_due_after_7_days(data_root, monkeypatch, age, due):
    calls = []

    def newest_age(backups_dir, now):
        calls.append(("age", backups_dir, now))
        return age

    def make_backup(root, now):
        calls.append(("make", root, now))
        return root / "Invoicing" / "backups" / "sample.zip"

    fake = SimpleNamespace(newest_age=newest_age, make_backup=make_backup)
    monkeypatch.setattr(guilogic, "_backup_module", lambda: fake)
    assert _startup(data_root).backup_due is due
    assert calls == [("age", data_root / "Invoicing" / "backups", NOW)]
    assert guilogic.run_backup(data_root, NOW).name == "sample.zip"
    assert calls[-1] == ("make", data_root, NOW)


def test_choose_data_root_writes_the_settings(data_root, tmp_path_factory, today, monkeypatch):
    monkeypatch.delenv(settings.ENV_DATA_ROOT)
    assert guilogic.startup(settings.read_settings(), NOW).needs_data_root
    before = sorted(path.name for path in (data_root / "Invoicing").iterdir())
    chosen = guilogic.choose_data_root(data_root, today)
    assert chosen == data_root.resolve()
    assert settings.read_settings()["data_root"] == str(data_root.resolve())
    # A folder that has `Invoicing/` does not change.
    assert sorted(path.name for path in (data_root / "Invoicing").iterdir()) == before
    plan = guilogic.startup(settings.read_settings(), NOW, hostname=HOST, pid=42)
    assert plan.data_root == chosen

    empty = tmp_path_factory.mktemp("new-root")
    chosen = guilogic.choose_data_root(empty, today)  # A new folder gets the skeleton.
    assert (chosen / "Invoicing" / "config.yaml").is_file()
    assert (chosen / "Invoicing" / "time" / "2026.csv").is_file()
    plan = guilogic.startup(settings.read_settings(), NOW, hostname=HOST, pid=42)
    assert plan.data_root == chosen


def test_choose_data_root_needs_a_folder(tmp_path, today):
    for folder in ("", tmp_path / "absent"):
        with pytest.raises(guilogic.GuiError):
            guilogic.choose_data_root(folder, today)
    assert settings.read_settings() == {}


# --- no Tk in the logic, and `gui.py` imports without a display ---


def test_guilogic_does_not_import_tk():
    source = Path(guilogic.__file__).read_text(encoding="utf-8")
    assert "tkinter" not in source
    assert "sv_ttk" not in source


def test_gui_imports_without_a_display(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    gui = importlib.reload(importlib.import_module("dullroar_invoicing.gui"))
    assert callable(gui.main)
    if gui.tk is not None:
        assert gui.tk._default_root is None  # The import made no window.
