import csv
from datetime import date

import pytest
import yaml

from dullroar_invoicing import settings
from dullroar_invoicing.cli import main

ID_ALPHABET = set("abcdefghjkmnpqrstuvwxyz23456789")


def _snapshot(folder):
    return {p: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_settings_path_is_isolated(_isolated_settings):
    assert settings.settings_path() == _isolated_settings / "settings.yaml"


def test_env_beats_settings_yaml(tmp_path, monkeypatch):
    settings.write_settings(tmp_path / "from-file")
    monkeypatch.setenv("INVOICING_DATA_ROOT", str(tmp_path / "from-env"))
    assert settings.resolve_data_root() == tmp_path / "from-env"


def test_settings_yaml_written_and_read_back(tmp_path):
    path = settings.write_settings(tmp_path / "root")
    assert path == settings.settings_path()
    expected = str((tmp_path / "root").resolve())
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == {"data_root": expected}
    assert settings.resolve_data_root() == (tmp_path / "root").resolve()


def test_empty_env_is_ignored(tmp_path, monkeypatch):
    settings.write_settings(tmp_path / "root")
    monkeypatch.setenv("INVOICING_DATA_ROOT", "  ")
    assert settings.resolve_data_root() == (tmp_path / "root").resolve()


def test_missing_data_root_gives_clear_error():
    with pytest.raises(settings.SettingsError) as exc:
        settings.resolve_data_root()
    message = str(exc.value)
    assert "inv init --data-root PATH" in message
    assert "\n" not in message


def test_settings_file_without_data_root_gives_clear_error():
    settings.set_last_client("beta")
    with pytest.raises(settings.SettingsError, match="inv init --data-root PATH"):
        settings.resolve_data_root()


def test_bad_settings_yaml_gives_one_line_error():
    path = settings.settings_path()
    path.write_text("data_root: [unclosed\n", encoding="utf-8")
    with pytest.raises(settings.SettingsError) as exc:
        settings.resolve_data_root()
    assert "\n" not in str(exc.value)
    path.write_text("- a list\n", encoding="utf-8")
    with pytest.raises(settings.SettingsError):
        settings.read_settings()


def test_last_client_is_kept(tmp_path):
    assert settings.get_last_client() is None
    settings.write_settings(tmp_path / "one")
    settings.set_last_client("beta")
    settings.write_settings(tmp_path / "two")
    assert settings.get_last_client() == "beta"
    assert settings.resolve_data_root() == (tmp_path / "two").resolve()


def test_init_skeleton_creates_files(tmp_path):
    created = settings.init_skeleton(tmp_path, today=date(2031, 5, 6))
    base = tmp_path / "Invoicing"
    assert set(created) == {
        base,
        base / "time",
        base / "config.yaml",
        base / "rates.csv",
        base / "pay_periods.csv",
        base / "invoices.csv",
        base / "time" / "2031.csv",
    }
    assert (base / "rates.csv").read_bytes() == b"client,effective_from,hourly_rate\n"
    assert (base / "pay_periods.csv").read_bytes() == b"period_start,period_end,pay_date\n"
    assert (base / "invoices.csv").read_bytes() == settings.INVOICES_HEADER.encode() + b"\n"
    assert (base / "time" / "2031.csv").read_bytes() == settings.TIME_HEADER.encode() + b"\n"
    assert settings.TIME_HEADER == "id,date,client,hours,description,invoice_id"


def test_config_template_is_valid_yaml_with_placeholders(tmp_path):
    settings.init_skeleton(tmp_path)
    text = (tmp_path / "Invoicing" / "config.yaml").read_text(encoding="utf-8")
    assert "\r" not in text
    config = yaml.safe_load(text)
    assert set(config) == {"me", "categories", "clients"}
    assert config["me"]["name"] == "<full name>"
    assert config["me"]["email"] == "<email>"
    assert [c["name"] for c in config["categories"]] == ["Meetings", "Discussions", "Analyses"]
    assert set(config["clients"]) == {"acme", "beta", "gamma"}
    assert config["clients"]["beta"]["bill_to"]["address_lines"] == ["<street>", "<city, ST zip>"]


def test_init_skeleton_never_overwrites(tmp_path):
    base = tmp_path / "Invoicing"
    base.mkdir()
    (base / "config.yaml").write_text("mine: true\n", encoding="utf-8")
    (base / "rates.csv").write_text("client,effective_from,hourly_rate\nx,2026-01-01,1.00\n")
    created = settings.init_skeleton(tmp_path, today=date(2026, 1, 1))
    assert base / "config.yaml" not in created
    assert base / "rates.csv" not in created
    assert base / "invoices.csv" in created
    assert (base / "config.yaml").read_text(encoding="utf-8") == "mine: true\n"
    assert (base / "rates.csv").read_text().endswith("x,2026-01-01,1.00\n")


def test_inv_init_creates_skeleton_and_is_idempotent(tmp_path, capsys):
    root = tmp_path / "root"
    assert main(["init", "--data-root", str(root)]) == 0
    out = capsys.readouterr().out
    base = root.resolve() / "Invoicing"
    year = date.today().year
    time_file = base / "time" / f"{year}.csv"
    for path in (
        base / "config.yaml",
        base / "rates.csv",
        base / "pay_periods.csv",
        base / "invoices.csv",
        time_file,
    ):
        assert path.is_file()
        assert f"Created {path}" in out
    assert str(settings.settings_path()) in out
    assert time_file.read_text(encoding="utf-8") == settings.TIME_HEADER + "\n"
    assert settings.resolve_data_root() == root.resolve()

    before = _snapshot(root)
    settings_before = settings.settings_path().read_bytes()
    assert main(["init", "--data-root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "Created" not in out
    assert "Nothing was created" in out
    assert _snapshot(root) == before
    assert settings.settings_path().read_bytes() == settings_before


def test_inv_init_reports_error_in_one_line(tmp_path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    assert main(["init", "--data-root", str(blocker)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("inv init: ")
    assert captured.err.count("\n") == 1


# --- fixtures and sample data ---


def _rows(path):
    raw = path.read_bytes()
    assert b"\r" not in raw
    assert not raw.startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_data_root_fixture(data_root, tmp_path):
    assert data_root == tmp_path
    assert settings.resolve_data_root() == data_root
    base = data_root / "Invoicing"
    assert (base / "rates.csv").is_file()
    assert (base / "time" / "2026.csv").is_file()
    assert (base / "config.yaml").is_file()


def test_today_fixture(today):
    assert today == date(2026, 11, 25)


def test_sample_rates_and_pay_periods(data_root):
    base = data_root / "Invoicing"
    rates = _rows(base / "rates.csv")
    assert [tuple(r.values()) for r in rates] == [
        ("acme", "2025-06-01", "170.00"),
        ("acme", "2026-07-01", "190.00"),
        ("beta", "2026-08-01", "180.00"),
        ("gamma", "2025-01-01", "180.00"),
    ]
    periods = _rows(base / "pay_periods.csv")
    assert len(periods) == 26
    assert tuple(periods[0].values()) == ("2025-12-14", "2025-12-27", "2026-01-03")
    assert tuple(periods[-1].values()) == ("2026-11-29", "2026-12-12", "2026-12-19")
    for row in periods:
        start = date.fromisoformat(row["period_start"])
        end = date.fromisoformat(row["period_end"])
        assert (end - start).days == 13
        assert (date.fromisoformat(row["pay_date"]) - end).days == 7


def test_sample_invoices_and_time(data_root):
    base = data_root / "Invoicing"
    invoices = _rows(base / "invoices.csv")
    assert list(invoices[0]) == settings.INVOICES_HEADER.split(",")
    assert [(r["client"], r["number"], r["source"], r["status"]) for r in invoices] == [
        ("beta", "1", "import", "final"),
        ("beta", "2", "import", "final"),
    ]

    entries = _rows(base / "time" / "2026.csv")
    assert list(entries[0]) == settings.TIME_HEADER.split(",")
    assert 10 <= len(entries) <= 14
    assert {r["client"] for r in entries} == {"acme", "beta"}
    ids = [r["id"] for r in entries]
    assert len(set(ids)) == len(ids)
    assert all(len(i) == 8 and set(i) <= ID_ALPHABET for i in ids)
    dates = [r["date"] for r in entries]
    assert "2026-06-30" in dates
    assert "2026-07-01" in dates
    per_day = [(r["client"], r["date"]) for r in entries]
    assert any(per_day.count(key) == 2 for key in per_day)
    for row in entries:
        assert row["description"].startswith(("Meetings: ", "Discussions: ", "Analyses: "))
        assert row["description"].endswith(".")

    # The billed entries agree with the invoice rows.
    invoice_ids = {r["invoice_id"] for r in invoices}
    assert {r["invoice_id"] for r in entries} - {""} == invoice_ids
    for invoice in invoices:
        billed = [r for r in entries if r["invoice_id"] == invoice["invoice_id"]]
        assert sum(float(r["hours"]) for r in billed) == float(invoice["hours"])
        assert float(invoice["hours"]) * float(invoice["rate"]) == float(invoice["amount"])
        for row in billed:
            assert invoice["period_start"] <= row["date"] <= invoice["period_end"]
