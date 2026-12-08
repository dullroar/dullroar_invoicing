from datetime import date
from decimal import Decimal

import pytest

from dullroar_invoicing import store, timeentries
from dullroar_invoicing.ids import ID_ALPHABET, ID_LENGTH
from dullroar_invoicing.settings import TIME_HEADER
from dullroar_invoicing.timeentries import TimeEntryError

UNBILLED_ID = "a2b3c4d5"  # 2026-06-30, acme, 3.0 hours
BILLED_ID = "j2k3m4n5"  # 2026-08-11, beta, on an invoice
SAMPLE_ROWS = 13
SAMPLE_UNBILLED = 9


def year_file(data_root, year):
    return data_root / "Invoicing" / "time" / f"{year}.csv"


def rows_of(data_root, year):
    return store.read_rows(year_file(data_root, year), TIME_HEADER)


def ids_of(data_root, year):
    return [row["id"] for row in rows_of(data_root, year)]


def test_add_writes_a_row_in_the_file_of_the_year(data_root):
    entry = timeentries.add_entry(
        data_root, "beta", date(2026, 11, 24), Decimal("2"), "Meeting: standup. Analysis: ADO 1234"
    )
    assert len(entry.id) == ID_LENGTH
    assert set(entry.id) <= set(ID_ALPHABET)
    assert entry.invoice_id is None
    assert rows_of(data_root, 2026)[-1] == {
        "id": entry.id,
        "date": "2026-11-24",
        "client": "beta",
        "hours": "2.0",
        "description": "Meetings: standup. Analyses: ADO 1234.",
        "invoice_id": "",
    }
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS + 1


def test_add_creates_the_file_of_a_new_year(data_root):
    assert not year_file(data_root, 2025).exists()
    entry = timeentries.add_entry(data_root, "acme", date(2025, 12, 31), Decimal("1.5"), "Old work")
    assert ids_of(data_root, 2025) == [entry.id]
    assert year_file(data_root, 2025).read_text(encoding="utf-8").startswith(TIME_HEADER + "\n")
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS


def test_add_ids_are_different(data_root):
    made = {
        timeentries.add_entry(data_root, "acme", date(2026, 1, 2), Decimal("1"), "x").id
        for _ in range(5)
    }
    assert len(made) == 5
    assert not made & set(ids_of(data_root, 2026)[:SAMPLE_ROWS])


def test_add_to_a_client_that_is_not_active(data_root):
    entry = timeentries.add_entry(data_root, "gamma", date(2026, 2, 3), Decimal("1"), "x")
    assert rows_of(data_root, 2026)[-1]["client"] == "gamma"
    assert entry.client == "gamma"


def test_add_unknown_client_is_an_error(data_root):
    with pytest.raises(TimeEntryError) as exc:
        timeentries.add_entry(data_root, "nobody", date(2026, 2, 3), Decimal("1"), "x")
    assert "nobody" in str(exc.value)
    assert "\n" not in str(exc.value)
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS


def test_add_unknown_category_is_an_error(data_root):
    with pytest.raises(TimeEntryError) as exc:
        timeentries.add_entry(
            data_root, "acme", date(2026, 2, 3), Decimal("1"), None, [("lunch", "pizza")]
        )
    assert "lunch" in str(exc.value)
    assert "\n" not in str(exc.value)
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS


@pytest.mark.parametrize("hours", [Decimal("0"), Decimal("-1"), Decimal("0.001")])
def test_add_hours_must_be_more_than_zero(data_root, hours):
    with pytest.raises(TimeEntryError):
        timeentries.add_entry(data_root, "acme", date(2026, 2, 3), hours, "x")
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS


def test_add_refuses_float_hours(data_root):
    with pytest.raises(TypeError):
        timeentries.add_entry(data_root, "acme", date(2026, 2, 3), 1.5, "x")


@pytest.mark.parametrize(
    ("hours", "text"),
    [
        (Decimal("3"), "3.0"),
        (Decimal("2.5"), "2.5"),
        (Decimal("2.50"), "2.5"),
        (Decimal("0.25"), "0.25"),
        (Decimal(7) / Decimal(3), "2.33"),
        (Decimal("2.335"), "2.34"),
        (Decimal("10"), "10.0"),
    ],
)
def test_format_hours(hours, text):
    assert timeentries.format_hours(hours) == text


def test_sections_and_free_text_give_the_same_description(data_root):
    day = date(2026, 11, 24)
    free = timeentries.add_entry(
        data_root, "beta", day, Decimal("2"), "Meetings: standup. Analysis: ADO 1234"
    )
    pairs = timeentries.add_entry(
        data_root,
        "beta",
        day,
        Decimal("2"),
        None,
        [("analyses", "ADO 1234"), ("MEETING", "standup")],
    )
    assert free.description == pairs.description == "Meetings: standup. Analyses: ADO 1234."


def test_build_description_joins_text_and_sections(data_root):
    categories = timeentries.load_config(data_root / "Invoicing" / "config.yaml").categories
    text = timeentries.build_description(
        "Note first. Meeting: standup", [("Meetings", "review."), ("discussion", " ")], categories
    )
    assert text == "Note first. Meetings: standup; review."
    assert timeentries.build_description(None, None, categories) == ""


def test_list_shows_unbilled_rows_only_by_default(data_root):
    entries = timeentries.list_entries(data_root)
    assert len(entries) == SAMPLE_UNBILLED
    assert all(entry.invoice_id is None for entry in entries)
    assert [entry.date for entry in entries] == sorted(entry.date for entry in entries)
    assert entries[0].id == UNBILLED_ID
    assert entries[0].hours == Decimal("3.0")


def test_list_with_billed_rows(data_root):
    entries = timeentries.list_entries(data_root, include_billed=True)
    assert len(entries) == SAMPLE_ROWS
    assert BILLED_ID in [entry.id for entry in entries]


def test_list_filters(data_root):
    acme = timeentries.list_entries(data_root, "acme")
    assert len(acme) == 5
    assert {entry.client for entry in acme} == {"acme"}
    span = timeentries.list_entries(
        data_root, include_billed=True, start=date(2026, 8, 11), end=date(2026, 8, 12)
    )
    assert [entry.id for entry in span] == [BILLED_ID, "p6q7r8s9"]
    with pytest.raises(TimeEntryError):
        timeentries.list_entries(data_root, "nobody")


def test_list_reads_all_year_files_but_not_conflict_copies(data_root):
    old = timeentries.add_entry(data_root, "acme", date(2025, 3, 4), Decimal("1"), "x")
    copy = data_root / "Invoicing" / "time" / "2026-OTHERHOST.csv"
    copy.write_text(year_file(data_root, 2026).read_text(encoding="utf-8"), encoding="utf-8")
    entries = timeentries.list_entries(data_root)
    assert entries[0].id == old.id
    assert len(entries) == SAMPLE_UNBILLED + 1


def test_edit_changes_the_row_in_place(data_root):
    before = rows_of(data_root, 2026)
    entry = timeentries.edit_entry(
        data_root, UNBILLED_ID, hours=Decimal("4.25"), text="Discussion: new plan"
    )
    after = rows_of(data_root, 2026)
    assert entry.hours == Decimal("4.25")
    assert after[0] == {
        "id": UNBILLED_ID,
        "date": "2026-06-30",
        "client": "acme",
        "hours": "4.25",
        "description": "Discussions: new plan.",
        "invoice_id": "",
    }
    assert after[1:] == before[1:]


def test_edit_with_no_description_input_keeps_the_description(data_root):
    old = timeentries.get_entry(data_root, UNBILLED_ID)
    entry = timeentries.edit_entry(data_root, UNBILLED_ID, day=date(2026, 7, 2))
    assert entry.description == old.description
    assert entry.hours == old.hours
    assert rows_of(data_root, 2026)[0]["date"] == "2026-07-02"


def test_edit_moves_the_row_to_the_file_of_the_new_year(data_root):
    entry = timeentries.edit_entry(data_root, UNBILLED_ID, day=date(2025, 12, 30))
    assert entry.date == date(2025, 12, 30)
    assert UNBILLED_ID not in ids_of(data_root, 2026)
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS - 1
    moved = rows_of(data_root, 2025)
    assert len(moved) == 1
    assert moved[0]["id"] == UNBILLED_ID
    assert moved[0]["date"] == "2025-12-30"
    assert moved[0]["description"] == "Meetings: Sample kickoff. Analyses: Sample table A."

    timeentries.edit_entry(data_root, UNBILLED_ID, day=date(2026, 1, 2))
    assert rows_of(data_root, 2025) == []
    assert ids_of(data_root, 2026)[-1] == UNBILLED_ID
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS


def test_edit_refuses_a_billed_row(data_root):
    before = year_file(data_root, 2026).read_bytes()
    with pytest.raises(TimeEntryError) as exc:
        timeentries.edit_entry(data_root, BILLED_ID, hours=Decimal("1"))
    assert "billed" in str(exc.value)
    assert "\n" not in str(exc.value)
    assert year_file(data_root, 2026).read_bytes() == before


def test_edit_unknown_id_is_an_error(data_root):
    with pytest.raises(TimeEntryError) as exc:
        timeentries.edit_entry(data_root, "zzzzzzzz", hours=Decimal("1"))
    assert "zzzzzzzz" in str(exc.value)


def test_remove_deletes_the_row(data_root):
    entry = timeentries.remove_entry(data_root, UNBILLED_ID)
    assert entry.id == UNBILLED_ID
    assert UNBILLED_ID not in ids_of(data_root, 2026)
    assert len(rows_of(data_root, 2026)) == SAMPLE_ROWS - 1


def test_remove_refuses_a_billed_row(data_root):
    before = year_file(data_root, 2026).read_bytes()
    with pytest.raises(TimeEntryError) as exc:
        timeentries.remove_entry(data_root, BILLED_ID)
    assert "billed" in str(exc.value)
    assert year_file(data_root, 2026).read_bytes() == before


def test_a_write_keeps_the_file_format(data_root):
    text = 'Has, comma and "quote"'
    timeentries.add_entry(data_root, "acme", date(2026, 2, 3), Decimal("1"), text)
    raw = year_file(data_root, 2026).read_bytes()
    assert b"\r" not in raw
    assert raw.startswith(TIME_HEADER.encode() + b"\n")
    assert rows_of(data_root, 2026)[-1]["description"] == text
