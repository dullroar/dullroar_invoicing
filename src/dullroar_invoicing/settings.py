"""Per-machine settings and the data root skeleton (spec 5.2 and 11.1).

`settings.yaml` is in the user configuration folder of the machine. It is not
synced. It holds the data root and the last client that the GUI used.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import yaml
from platformdirs import user_config_dir

APP_NAME = "dullroar_invoicing"
ENV_DATA_ROOT = "INVOICING_DATA_ROOT"
SETTINGS_FILE = "settings.yaml"
INVOICING_DIR = "Invoicing"

RATES_HEADER = "client,effective_from,hourly_rate"
PAY_PERIODS_HEADER = "period_start,period_end,pay_date"
INVOICES_HEADER = (
    "invoice_id,client,number,invoice_date,period_start,period_end,hours,rate,amount,"
    "pdf_path,sent_date,paid_date,status,source"
)
TIME_HEADER = "id,date,client,hours,description,invoice_id"

CONFIG_TEMPLATE = """\
# Invoicing configuration. Personal details live only here (never in the repository).
me:
  name: "<full name>"
  address_lines: ["<street>", "<city, ST zip>"]
  phone: "<phone>"
  email: "<email>"
  tax_id_note: "Tax ID: on file"

categories:              # order = output order; names are always written plural
  - name: Meetings
    aliases: [Meeting]
  - name: Discussions
    aliases: [Discussion]
  - name: Analyses
    aliases: [Analysis]

clients:
  acme:
    name: "Acme Example"
    active: true
    cadence: monthly                # monthly | pay_periods
    layout: direct                  # direct | agency
    pdf_folder: "Acme Example"
    file_label: "ACME"               # -> "2026-12-01 - ACME Invoice.pdf"
    number_start: 1                 # used only when no numbered invoice exists yet
    for_line: "Project work for ACME for month of {period_month}."
  beta:
    name: "Beta Example"
    active: true
    cadence: pay_periods
    layout: agency
    pdf_folder: "Beta Agency"
    file_label: "BETA"
    number_start: 1
    for_line: "Data Engineer/Architect functions for Beta Example"
    bill_to:
      name: "Example Staffing Agency, LLC"
      address_lines: ["<street>", "<city, ST zip>"]
  gamma:
    name: "Gamma Example"
    active: false
    cadence: monthly
    layout: direct
    pdf_folder: "Gamma Example"
    file_label: "Gamma Example"
    number_start: 1
    for_line: "Work for Gamma Example for month of {period_month}."
"""


class SettingsError(Exception):
    """A settings problem. The message is one line for the user."""


def settings_path() -> Path:
    """Return the path of `settings.yaml` on this machine."""
    return Path(user_config_dir(APP_NAME)) / SETTINGS_FILE


def read_settings() -> dict:
    """Return the content of `settings.yaml`. Return an empty dict if there is no file."""
    path = settings_path()
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except FileNotFoundError:
        return {}
    except yaml.YAMLError:
        raise SettingsError(f"Cannot read {path}: the file is not valid YAML.") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SettingsError(f"Cannot read {path}: the file must contain keys and values.")
    return data


def _write(data: dict) -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        yaml.safe_dump(data, handle, default_flow_style=False, allow_unicode=True)
    return path


def write_settings(data_root: str | os.PathLike[str]) -> Path:
    """Write the data root to `settings.yaml`. Keep the other keys. Return the file path."""
    data = read_settings()
    data["data_root"] = str(Path(data_root).expanduser().resolve())
    return _write(data)


def resolve_data_root() -> Path:
    """Return the data root: the environment variable first, then `settings.yaml`."""
    from_env = os.environ.get(ENV_DATA_ROOT, "").strip()
    if from_env:
        return Path(from_env).expanduser()
    from_file = read_settings().get("data_root")
    if isinstance(from_file, str) and from_file.strip():
        return Path(from_file.strip()).expanduser()
    raise SettingsError("No data root is set. Run: inv init --data-root PATH")


def get_last_client() -> str | None:
    """Return the client that the GUI used last, or None."""
    value = read_settings().get("last_client")
    return value if isinstance(value, str) and value else None


def set_last_client(client: str) -> None:
    """Record the client that the GUI used last. Keep the other keys."""
    data = read_settings()
    data["last_client"] = client
    _write(data)


def _create(path: Path, text: str) -> bool:
    """Create a file. Return False and change nothing if the file exists."""
    try:
        with path.open("x", encoding="utf-8", newline="") as handle:
            handle.write(text)
    except FileExistsError:
        return False
    return True


def init_skeleton(data_root: str | os.PathLike[str], today: date | None = None) -> list[Path]:
    """Create the `Invoicing/` skeleton in the data root. Return the paths it created.

    An existing file is never changed. So a second call creates nothing.
    """
    year = (today or date.today()).year
    base = Path(data_root).expanduser() / INVOICING_DIR
    files = [
        (base / "config.yaml", CONFIG_TEMPLATE),
        (base / "rates.csv", RATES_HEADER + "\n"),
        (base / "pay_periods.csv", PAY_PERIODS_HEADER + "\n"),
        (base / "invoices.csv", INVOICES_HEADER + "\n"),
        (base / "time" / f"{year}.csv", TIME_HEADER + "\n"),
    ]
    created: list[Path] = []
    for folder in (base, base / "time"):
        if not folder.is_dir():
            folder.mkdir(parents=True)
            created.append(folder)
    for path, text in files:
        if _create(path, text):
            created.append(path)
    return created
