"""Shared fixtures. Tests use only the fake data in `sample-data/`."""

import shutil
from datetime import date
from pathlib import Path

import pytest

from dullroar_invoicing import settings

SAMPLE_DATA = Path(__file__).resolve().parent.parent / "sample-data"


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path_factory, monkeypatch):
    """Keep every test away from the real settings and the real data root."""
    config_dir = tmp_path_factory.mktemp("user-config")
    monkeypatch.setattr(settings, "user_config_dir", lambda *args, **kwargs: str(config_dir))
    monkeypatch.delenv(settings.ENV_DATA_ROOT, raising=False)
    return config_dir


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    """A copy of `sample-data/` in a temporary folder, set as the data root."""
    shutil.copytree(SAMPLE_DATA, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv(settings.ENV_DATA_ROOT, str(tmp_path))
    return tmp_path


@pytest.fixture
def today():
    return date(2026, 11, 25)
