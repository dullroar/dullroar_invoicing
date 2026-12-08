"""The launcher files, the GUI script entry and the README (spec 11.1 and 11.6)."""

import os
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Each command of spec 11.1, as the README must show it.
COMMANDS = [
    "inv init --data-root",
    "inv add",
    "inv list",
    "inv edit",
    "inv rm",
    "inv invoice ",
    "inv invoices",
    "inv sent",
    "inv paid",
    "inv void",
    "inv sql",
    "inv shell",
    "inv import pdfs",
    "inv import sheets",
    "inv import report",
    "inv import move-agency",
    "inv doctor",
    "inv backup",
    "inv gui",
]


def _lines(name: str) -> list[str]:
    return (ROOT / name).read_text(encoding="utf-8").splitlines()


def _readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def test_cmd_launcher_command_lines():
    lines = _lines("Invoicing.cmd")
    assert lines[0] == "@echo off"
    commands = [line for line in lines[1:] if line and not line.lower().startswith("rem ")]
    assert commands == ['start "" /min uv run --project "%~dp0." inv-gui']


def test_sh_launcher_command_lines():
    lines = _lines("invoicing.sh")
    assert lines[0] == "#!/usr/bin/env sh"
    commands = [line for line in lines[1:] if line and not line.startswith("#")]
    assert commands == ['exec uv run --project "$(dirname "$0")" inv gui']


def test_sh_launcher_is_executable():
    path = ROOT / "invoicing.sh"
    if os.name != "nt":
        assert os.access(path, os.X_OK)
    if not (ROOT / ".git").exists():
        return
    result = subprocess.run(
        ["git", "ls-files", "--stage", "--", "invoicing.sh"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0 and result.stdout.strip():  # The file is in the Git index.
        assert result.stdout.startswith("100755 ")


def test_gui_script_entry():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["gui-scripts"] == {"inv-gui": "dullroar_invoicing.gui:main"}
    assert project["scripts"] == {"inv": "dullroar_invoicing.cli:main"}


def test_gui_entry_point_exists():
    from dullroar_invoicing import gui

    assert callable(gui.main)


@pytest.mark.parametrize("command", COMMANDS)
def test_readme_has_command(command):
    assert command in _readme()


@pytest.mark.parametrize(
    "text",
    [
        "uv sync",
        "<data_root>",
        "Invoicing.cmd",
        "invoicing.sh",
        "shortcut",
        "config.yaml",
        "INVOICING_DATA_ROOT",
        "rclone",
        "onedrive",
    ],
)
def test_readme_has_topic(text):
    assert text in _readme()


@pytest.mark.parametrize("key", ["me:", "categories:", "clients:", "cadence", "layout", "for_line"])
def test_readme_has_config_key(key):
    assert key in _readme()
