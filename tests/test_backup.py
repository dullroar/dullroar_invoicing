import argparse
import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from dullroar_invoicing import backup, cli

NOW = datetime(2026, 11, 25, 9, 30, 15)


def _names(path):
    with zipfile.ZipFile(path) as archive:
        return sorted(archive.namelist())


def test_zip_holds_config_and_every_csv(data_root):
    path = backup.make_backup(data_root, NOW)

    assert path == data_root / "Invoicing" / "backups" / "2026-11-25T093015.zip"
    assert _names(path) == [
        "config.yaml",
        "invoices.csv",
        "pay_periods.csv",
        "rates.csv",
        "time/2026.csv",
    ]
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        source = data_root / "Invoicing" / "time" / "2026.csv"
        assert archive.read("time/2026.csv") == source.read_bytes()


def test_zip_does_not_hold_the_backups_folder(data_root):
    invoicing = data_root / "Invoicing"
    backup.make_backup(data_root, NOW)
    # A CSV file in backups/ and a file that is not CSV must not go into the zip.
    (invoicing / "backups" / "stray.csv").write_text("a,b\n", encoding="utf-8")
    (invoicing / "notes.txt").write_text("text\n", encoding="utf-8")
    (invoicing / "time" / "2025.CSV").write_text("id\n", encoding="utf-8")

    path = backup.make_backup(data_root, NOW + timedelta(seconds=1))

    names = _names(path)
    assert not [name for name in names if name.startswith("backups")]
    assert "notes.txt" not in names
    assert "time/2025.CSV" in names
    assert not list((invoicing / "backups").glob("*.tmp"))


def test_25_backups_leave_the_newest_20(data_root):
    made = [backup.make_backup(data_root, NOW + timedelta(minutes=n)) for n in range(25)]

    folder = backup.backups_dir(data_root)
    remaining = sorted(p.name for p in folder.glob("*.zip"))
    assert len(remaining) == 20
    assert remaining == [p.name for p in made[5:]]


def test_prune_keeps_other_files(tmp_path):
    for day in range(1, 6):
        (tmp_path / f"2026-01-0{day}T120000.zip").write_bytes(b"")
    (tmp_path / "invoices-LAPTOP-B.csv").write_text("x\n", encoding="utf-8")
    (tmp_path / "my-copy.zip").write_bytes(b"")

    removed = backup.prune(tmp_path, keep=2)

    assert [p.name for p in removed] == [
        "2026-01-01T120000.zip",
        "2026-01-02T120000.zip",
        "2026-01-03T120000.zip",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "2026-01-04T120000.zip",
        "2026-01-05T120000.zip",
        "invoices-LAPTOP-B.csv",
        "my-copy.zip",
    ]
    assert backup.prune(tmp_path / "missing") == []
    with pytest.raises(ValueError):
        backup.prune(tmp_path, keep=0)


def test_newest_age(data_root):
    folder = backup.backups_dir(data_root)
    assert backup.newest_age(folder, NOW) is None

    backup.make_backup(data_root, NOW - timedelta(days=9))
    backup.make_backup(data_root, NOW - timedelta(days=8, hours=2))

    assert backup.newest_age(folder, NOW) == timedelta(days=8, hours=2)
    aware = NOW.astimezone(UTC)
    assert backup.newest_age(folder, aware) == timedelta(days=8, hours=2)


def test_no_invoicing_folder_is_an_error(tmp_path):
    with pytest.raises(backup.BackupError, match="inv init"):
        backup.make_backup(tmp_path, NOW)
    (tmp_path / "Invoicing").mkdir()
    with pytest.raises(backup.BackupError, match="no config.yaml"):
        backup.make_backup(tmp_path, NOW)
    assert not (tmp_path / "Invoicing" / "backups").exists()


def test_cli_handler(data_root, capsys):
    assert cli._backup(argparse.Namespace(), NOW) == 0

    path = data_root / "Invoicing" / "backups" / "2026-11-25T093015.zip"
    assert capsys.readouterr().out.strip() == f"Saved {path}"
    assert "config.yaml" in _names(path)


def test_cli_handler_without_data_root(capsys):
    assert cli._backup(argparse.Namespace(), NOW) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("inv backup: ")
    assert "inv init" in captured.err


def test_inv_backup_command_makes_a_zip(data_root, capsys):
    # Go through the parser, so a command without its handler fails here.
    assert cli.main(["backup"]) == 0

    assert capsys.readouterr().out.startswith("Saved ")
    assert len(list(backup.backups_dir(data_root).glob("*.zip"))) == 1
