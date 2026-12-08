"""Load and validate `config.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from string import Formatter
from typing import Any

import yaml

from dullroar_invoicing.model import CADENCES, LAYOUTS, BillTo, Category, Client, Me

FOR_LINE_PLACEHOLDERS = ("period_month", "period_start", "period_end")

_TOP_KEYS = ("me", "categories", "clients")
_ME_KEYS = ("name", "address_lines", "phone", "email", "tax_id_note")
_CATEGORY_KEYS = ("name", "aliases")
_BILL_TO_KEYS = ("name", "address_lines")
_CLIENT_KEYS = (
    "name",
    "active",
    "cadence",
    "layout",
    "pdf_folder",
    "file_label",
    "number_start",
    "for_line",
    "bill_to",
)
_CLIENT_REQUIRED = ("name", "cadence", "layout", "pdf_folder", "file_label", "for_line")


class ConfigError(ValueError):
    """A problem in `config.yaml`. The message is one line."""


@dataclass(frozen=True)
class Config:
    me: Me
    categories: tuple[Category, ...]
    clients: dict[str, Client]  # in file order


def load_config(path: str | Path) -> Config:
    """Read `config.yaml` at `path` and return the checked `Config`."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name} is not valid YAML: {_one_line(exc)}") from exc

    top = _mapping(data, "config")
    _no_unknown_keys(top, _TOP_KEYS, "")
    for key in _TOP_KEYS:
        if key not in top:
            raise ConfigError(f"{key}: the key is missing")
    return Config(
        me=_load_me(top["me"]),
        categories=_load_categories(top["categories"]),
        clients=_load_clients(top["clients"]),
    )


def _one_line(exc: Exception) -> str:
    return " ".join(str(exc).split())


def _mapping(value: Any, where: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: must be a mapping")
    return value


def _no_unknown_keys(mapping: dict, allowed: tuple[str, ...], where: str) -> None:
    for key in mapping:
        if key not in allowed:
            name = f"{where}.{key}" if where else str(key)
            raise ConfigError(f"{name}: unknown key")


def _text(mapping: dict, key: str, where: str, *, required: bool = True) -> str:
    if key not in mapping:
        if required:
            raise ConfigError(f"{where}.{key}: the key is missing")
        return ""
    value = mapping[key]
    if not isinstance(value, str) or (required and not value.strip()):
        raise ConfigError(f"{where}.{key}: must be a text value that is not empty")
    return value


def _text_list(mapping: dict, key: str, where: str) -> tuple[str, ...]:
    value = mapping.get(key)
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{where}.{key}: must be a list of text values")
    return tuple(value)


def _load_me(value: Any) -> Me:
    me = _mapping(value, "me")
    _no_unknown_keys(me, _ME_KEYS, "me")
    return Me(
        name=_text(me, "name", "me"),
        address_lines=_text_list(me, "address_lines", "me"),
        phone=_text(me, "phone", "me", required=False),
        email=_text(me, "email", "me", required=False),
        tax_id_note=_text(me, "tax_id_note", "me", required=False),
    )


def _load_categories(value: Any) -> tuple[Category, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError("categories: must be a list that is not empty")
    categories = []
    names: dict[str, str] = {}  # lower-case name -> name
    for index, item in enumerate(value):
        where = f"categories[{index}]"
        entry = _mapping(item, where)
        _no_unknown_keys(entry, _CATEGORY_KEYS, where)
        name = _text(entry, "name", where)
        if name.lower() in names:
            raise ConfigError(f"categories: the name '{name}' is used more than once")
        names[name.lower()] = name
        categories.append(Category(name=name, aliases=_text_list(entry, "aliases", where)))

    owners: dict[str, str] = {}  # lower-case alias -> category name
    for category in categories:
        for alias in category.aliases:
            low = alias.lower()
            if not alias.strip():
                raise ConfigError(f"categories: '{category.name}' has an empty alias")
            if low in names:
                raise ConfigError(
                    f"categories: the alias '{alias}' of '{category.name}' "
                    f"is also the category name '{names[low]}'"
                )
            if low in owners:
                raise ConfigError(
                    f"categories: the alias '{alias}' is used more than once "
                    f"('{owners[low]}' and '{category.name}')"
                )
            owners[low] = category.name
    return tuple(categories)


def _load_clients(value: Any) -> dict[str, Client]:
    raw = _mapping(value, "clients")
    if not raw:
        raise ConfigError("clients: must have one client or more")
    clients: dict[str, Client] = {}
    for key, item in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise ConfigError(f"clients: the client key {key!r} must be a text value")
        clients[key] = _load_client(key, item)
    return clients


def _load_client(key: str, value: Any) -> Client:
    where = f"clients.{key}"
    raw = _mapping(value, where)
    _no_unknown_keys(raw, _CLIENT_KEYS, where)
    for name in _CLIENT_REQUIRED:
        _text(raw, name, where)

    cadence = raw["cadence"]
    if cadence not in CADENCES:
        raise ConfigError(f"{where}.cadence: '{cadence}' is not one of {', '.join(CADENCES)}")
    layout = raw["layout"]
    if layout not in LAYOUTS:
        raise ConfigError(f"{where}.layout: '{layout}' is not one of {', '.join(LAYOUTS)}")

    active = raw.get("active", True)
    if not isinstance(active, bool):
        raise ConfigError(f"{where}.active: must be true or false")
    number_start = raw.get("number_start", 1)
    if isinstance(number_start, bool) or not isinstance(number_start, int) or number_start < 1:
        raise ConfigError(f"{where}.number_start: must be an integer of 1 or more")

    bill_to = None
    if raw.get("bill_to") is not None:
        bill_where = f"{where}.bill_to"
        bill_raw = _mapping(raw["bill_to"], bill_where)
        _no_unknown_keys(bill_raw, _BILL_TO_KEYS, bill_where)
        bill_to = BillTo(
            name=_text(bill_raw, "name", bill_where),
            address_lines=_text_list(bill_raw, "address_lines", bill_where),
        )
    if layout == "agency" and bill_to is None:
        raise ConfigError(f"{where}: the layout 'agency' needs bill_to")

    _check_for_line(raw["for_line"], where)
    return Client(
        key=key,
        name=raw["name"],
        cadence=cadence,
        layout=layout,
        pdf_folder=raw["pdf_folder"],
        file_label=raw["file_label"],
        for_line=raw["for_line"],
        active=active,
        number_start=number_start,
        bill_to=bill_to,
    )


def _check_for_line(for_line: str, where: str) -> None:
    try:
        fields = [field for _, field, _, _ in Formatter().parse(for_line) if field is not None]
    except ValueError as exc:
        raise ConfigError(f"{where}.for_line: bad placeholder syntax ({exc})") from exc
    for field in fields:
        if field not in FOR_LINE_PLACEHOLDERS:
            allowed = ", ".join("{" + name + "}" for name in FOR_LINE_PLACEHOLDERS)
            bad = "{" + field + "}"
            raise ConfigError(f"{where}.for_line: unknown placeholder '{bad}' (use {allowed})")
