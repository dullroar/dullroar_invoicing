import copy
from dataclasses import FrozenInstanceError, fields
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from dullroar_invoicing import model
from dullroar_invoicing.config import Config, ConfigError, load_config
from dullroar_invoicing.ids import ID_ALPHABET, new_id

SAMPLE = Path(__file__).resolve().parents[1] / "sample-data" / "Invoicing" / "config.yaml"
REQUIRED_CLIENT_KEYS = ["name", "cadence", "layout", "pdf_folder", "file_label", "for_line"]
TEXT = "Meetings: Data strategy."


@pytest.fixture(scope="module")
def _raw_seed():
    """Read the synthetic sample once for this test module."""
    return yaml.safe_load(SAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def raw(_raw_seed):
    """Give each test an independent copy of the sample config."""
    return copy.deepcopy(_raw_seed)


def load(tmp_path, data) -> Config:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return load_config(path)


def error_of(tmp_path, data) -> str:
    with pytest.raises(ConfigError) as exc:
        load(tmp_path, data)
    message = str(exc.value)
    assert "\n" not in message
    return message


# --- the sample config ---


def test_sample_loads_three_clients_in_file_order():
    config = load_config(SAMPLE)
    assert list(config.clients) == ["acme", "beta", "gamma"]
    assert [c.name for c in config.clients.values()] == [
        "Acme Example",
        "Beta Example",
        "Gamma Example",
    ]


def test_sample_values():
    config = load_config(SAMPLE)
    assert config.me.name == "Pat Example"
    assert config.me.address_lines == ("1 Main St", "Anytown, ST 00000")
    assert [c.name for c in config.categories] == ["Meetings", "Discussions", "Analyses"]
    assert config.categories[2].aliases == ("Analysis",)

    acme = config.clients["acme"]
    assert (acme.key, acme.cadence, acme.layout, acme.active) == ("acme", "monthly", "direct", True)
    assert (acme.pdf_folder, acme.file_label) == ("Acme Example", "ACME")
    assert acme.number_start == 1
    assert "{period_month}" in acme.for_line
    assert acme.bill_to is None

    beta = config.clients["beta"]
    assert (beta.cadence, beta.layout) == ("pay_periods", "agency")
    assert (beta.pdf_folder, beta.file_label) == ("Beta Agency", "BETA")
    assert beta.bill_to is not None
    assert beta.bill_to.name == "Example Staffing Agency, LLC"
    assert len(beta.bill_to.address_lines) == 2

    assert config.clients["gamma"].active is False


def test_load_accepts_str_path():
    assert isinstance(load_config(str(SAMPLE)), Config)


def test_defaults_for_optional_keys(tmp_path, raw):
    del raw["clients"]["acme"]["active"]
    del raw["clients"]["acme"]["number_start"]
    del raw["me"]["phone"]
    config = load(tmp_path, raw)
    assert config.clients["acme"].active is True
    assert config.clients["acme"].number_start == 1
    assert config.me.phone == ""


def test_all_placeholders_are_allowed(tmp_path, raw):
    raw["clients"]["acme"]["for_line"] = "{period_month}: {period_start} to {period_end}"
    assert load(tmp_path, raw).clients["acme"].for_line.startswith("{period_month}")


# --- file errors ---


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path / "config.yaml")
    assert "config.yaml" in str(exc.value)


def test_bad_yaml(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("me: [unclosed\nclients: {\n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_config(path)
    assert "\n" not in str(exc.value)
    assert "YAML" in str(exc.value)


@pytest.mark.parametrize("text", ["", "- a\n- b\n", "just text\n"])
def test_top_level_must_be_a_mapping(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


# --- unknown and missing keys ---


def test_unknown_top_key(tmp_path, raw):
    raw["colour"] = "blue"
    assert "colour" in error_of(tmp_path, raw)


def test_unknown_me_key(tmp_path, raw):
    raw["me"]["fax"] = "none"
    assert "me.fax" in error_of(tmp_path, raw)


def test_unknown_category_key(tmp_path, raw):
    raw["categories"][0]["alias"] = ["Meeting"]
    assert "alias" in error_of(tmp_path, raw)


def test_unknown_client_key(tmp_path, raw):
    raw["clients"]["beta"]["cadance"] = "monthly"
    assert "clients.beta.cadance" in error_of(tmp_path, raw)


def test_unknown_bill_to_key(tmp_path, raw):
    raw["clients"]["beta"]["bill_to"]["phone"] = "555-0101"
    assert "clients.beta.bill_to.phone" in error_of(tmp_path, raw)


@pytest.mark.parametrize("key", ["me", "categories", "clients"])
def test_missing_top_key(tmp_path, raw, key):
    del raw[key]
    assert key in error_of(tmp_path, raw)


@pytest.mark.parametrize("key", REQUIRED_CLIENT_KEYS)
def test_missing_client_key(tmp_path, raw, key):
    del raw["clients"]["gamma"][key]
    assert f"clients.gamma.{key}" in error_of(tmp_path, raw)


def test_missing_me_name(tmp_path, raw):
    del raw["me"]["name"]
    assert "me.name" in error_of(tmp_path, raw)


# --- enums and types ---


def test_bad_cadence(tmp_path, raw):
    raw["clients"]["acme"]["cadence"] = "weekly"
    message = error_of(tmp_path, raw)
    assert "clients.acme.cadence" in message
    assert "weekly" in message


def test_bad_layout(tmp_path, raw):
    raw["clients"]["gamma"]["layout"] = "fancy"
    message = error_of(tmp_path, raw)
    assert "clients.gamma.layout" in message
    assert "fancy" in message


def test_active_must_be_bool(tmp_path, raw):
    raw["clients"]["acme"]["active"] = "yes please"
    assert "clients.acme.active" in error_of(tmp_path, raw)


@pytest.mark.parametrize("value", [0, -1, "1", 1.5, True])
def test_bad_number_start(tmp_path, raw, value):
    raw["clients"]["acme"]["number_start"] = value
    assert "clients.acme.number_start" in error_of(tmp_path, raw)


def test_address_lines_must_be_a_list(tmp_path, raw):
    raw["me"]["address_lines"] = "1 Main St"
    assert "me.address_lines" in error_of(tmp_path, raw)


def test_clients_must_not_be_empty(tmp_path, raw):
    raw["clients"] = {}
    assert "clients" in error_of(tmp_path, raw)


def test_categories_must_not_be_empty(tmp_path, raw):
    raw["categories"] = []
    assert "categories" in error_of(tmp_path, raw)


# --- agency needs bill_to ---


def test_agency_needs_bill_to(tmp_path, raw):
    del raw["clients"]["beta"]["bill_to"]
    message = error_of(tmp_path, raw)
    assert "clients.beta" in message
    assert "bill_to" in message


def test_direct_becomes_agency_without_bill_to(tmp_path, raw):
    raw["clients"]["acme"]["layout"] = "agency"
    assert "clients.acme" in error_of(tmp_path, raw)


def test_bill_to_needs_name(tmp_path, raw):
    del raw["clients"]["beta"]["bill_to"]["name"]
    assert "clients.beta.bill_to.name" in error_of(tmp_path, raw)


# --- category names and aliases ---


def test_duplicate_category_name(tmp_path, raw):
    raw["categories"].append({"name": "meetings"})
    assert "meetings" in error_of(tmp_path, raw)


def test_alias_collision_between_two_categories(tmp_path, raw):
    raw["categories"][1]["aliases"] = ["Discussion", "MEETING"]
    message = error_of(tmp_path, raw)
    assert "MEETING" in message
    assert "Meetings" in message
    assert "Discussions" in message


def test_alias_equal_to_a_category_name(tmp_path, raw):
    raw["categories"][0]["aliases"] = ["analyses"]
    assert "analyses" in error_of(tmp_path, raw)


def test_alias_twice_in_one_category(tmp_path, raw):
    raw["categories"][0]["aliases"] = ["Meeting", "meeting"]
    assert "meeting" in error_of(tmp_path, raw)


# --- for_line placeholders ---


@pytest.mark.parametrize("placeholder", ["{month}", "{}", "{0}", "{period_month.year}"])
def test_for_line_unknown_placeholder(tmp_path, raw, placeholder):
    raw["clients"]["acme"]["for_line"] = f"Work for month of {placeholder}."
    message = error_of(tmp_path, raw)
    assert "clients.acme.for_line" in message


def test_for_line_unbalanced_brace(tmp_path, raw):
    raw["clients"]["acme"]["for_line"] = "Work for month of {period_month."
    assert "clients.acme.for_line" in error_of(tmp_path, raw)


# --- ids ---


def test_new_id_length_and_alphabet():
    assert ID_ALPHABET == "abcdefghjkmnpqrstuvwxyz23456789"
    ids = [new_id() for _ in range(200)]
    for value in ids:
        assert len(value) == 8
        assert set(value) <= set(ID_ALPHABET)
    assert len(set(ids)) == len(ids)


# --- model ---

DAY = date(2026, 11, 24)


def make_invoice(**changes):
    values = {
        "invoice_id": "abcdefgh",
        "client": "beta",
        "number": 9,
        "invoice_date": DAY,
        "period_start": date(2026, 11, 15),
        "period_end": date(2026, 11, 28),
        "hours": Decimal("21.0"),
        "rate": Decimal("180.00"),
        "amount": Decimal("3780.00"),
        "pdf_path": "Beta Agency/2026/2026-11-24 - BETA Invoice.pdf",
    }
    values.update(changes)
    return model.Invoice(**values)


def test_model_classes_are_frozen():
    entry = model.TimeEntry("abcdefgh", DAY, "beta", Decimal("2.0"), TEXT)
    assert entry.invoice_id is None
    with pytest.raises(FrozenInstanceError):
        entry.hours = Decimal("3.0")
    with pytest.raises(FrozenInstanceError):
        model.Category("Meetings").name = "Calls"
    with pytest.raises(FrozenInstanceError):
        model.PayPeriod(DAY, DAY, DAY).pay_date = DAY


def test_invoice_defaults_and_optional_fields():
    invoice = make_invoice(number=None, rate=None)
    assert (invoice.status, invoice.source) == ("final", "app")
    assert invoice.sent_date is None
    assert invoice.paid_date is None
    assert invoice.number is None
    assert invoice.rate is None


def test_no_float_in_a_money_field():
    with pytest.raises(TypeError):
        make_invoice(amount=1890.0)
    with pytest.raises(TypeError):
        make_invoice(rate=90.0)
    with pytest.raises(TypeError):
        model.InvoiceLine(DAY, Decimal("2.0"), TEXT, 90.0, Decimal("360.00"))
    with pytest.raises(TypeError):
        model.InvoiceLine(DAY, Decimal("2.0"), TEXT, Decimal("180.00"), 180.0)
    with pytest.raises(TypeError):
        model.TimeEntry("abcdefgh", DAY, "beta", 2.0, TEXT)


def test_no_money_field_is_declared_as_float():
    for cls in (model.TimeEntry, model.Invoice, model.InvoiceLine):
        for field in fields(cls):
            assert "float" not in str(field.type)
